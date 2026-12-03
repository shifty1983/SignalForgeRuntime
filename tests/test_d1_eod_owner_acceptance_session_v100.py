from __future__ import annotations

import json
import contextlib
import io
import uuid
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.workflow.owner_authorization import d1_eod_owner_acceptance_session_v100 as session


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.base = session.ROOT / session.PACKAGE / "fixtures"
        self.base.mkdir(parents=True, exist_ok=True)
        self.root = self.base / ("fixture_" + uuid.uuid4().hex)
        self.root.mkdir()
        (self.root / "d1_eod_fixture_marker.json").write_text(
            json.dumps({"fixture_only": True, "path": self.root.name}), encoding="utf-8"
        )

    def tearDown(self):
        for path in self.root.iterdir():
            path.unlink()
        self.root.rmdir()

    def inputs(self, *values):
        values = iter(values)
        return lambda _prompt: next(values)

    def run_session(self, **kwargs):
        with contextlib.redirect_stdout(io.StringIO()):
            return session.run_session(**kwargs)

    def test_two_separate_decisions_and_independent_verification(self):
        result = self.run_session(fixture_root=self.root, input_fn=self.inputs(
            "ISOLATED TEST OWNER", "APPROVE POLICY_ACCEPTANCE", "policy rationale",
            "ISOLATED TEST OWNER", "REJECT SOURCE_QUALIFICATION", "source rationale"))
        self.assertEqual(len(result["decisions"]), 2)
        verified = session.verify_decisions(self.root, fixture=True)
        self.assertEqual(verified["policy"]["decision"], "APPROVE")
        self.assertEqual(verified["source"]["decision"], "REJECT")
        self.assertNotEqual(verified["policy"]["decision_id"], verified["source"]["decision_id"])
        for item in verified.values():
            record = json.loads((self.root / ("d1_eod_policy_acceptance_v100.json" if item["decision_id"].startswith("D1_EOD_POLICY") else "eod_replay_source_qualification_v100.json")).read_text())
            self.assertIn("fixture_only", record)
            self.assertTrue(record["fixture_only"])

    def test_altered_physical_hash_fails_closed(self):
        altered = {k: dict(v) for k, v in session.EXPECTED.items()}
        path = next(iter(altered["policy"]))
        altered["policy"][path] = "0" * 64
        with self.assertRaisesRegex(session.DecisionBlocked, "PHYSICAL_EVIDENCE_HASH_MISMATCH"):
            session.verify_evidence(expected=altered)

    def test_identity_and_incomplete_decisions_rejected(self):
        with self.assertRaisesRegex(session.DecisionBlocked, "OWNER_IDENTITY_ATTESTATION_MISMATCH"):
            self.run_session(fixture_root=self.root, input_fn=self.inputs("wrong"))
        with self.assertRaisesRegex(session.DecisionBlocked, "OWNER_RATIONALE_REQUIRED"):
            self.run_session(fixture_root=self.root, input_fn=self.inputs(
                "ISOLATED TEST OWNER", "APPROVE POLICY_ACCEPTANCE", ""))
        self.assertFalse((self.root / "d1_eod_policy_acceptance_v100.json").exists())

    def test_duplicate_publication_preserves_existing_records_without_prompting(self):
        self.run_session(fixture_root=self.root, input_fn=self.inputs(
            "ISOLATED TEST OWNER", "APPROVE POLICY_ACCEPTANCE", "p",
            "ISOLATED TEST OWNER", "APPROVE SOURCE_QUALIFICATION", "s"))
        before = {p.name: session.sha(p) for p in self.root.glob("*.json") if p.name != "d1_eod_fixture_marker.json"}
        result = self.run_session(fixture_root=self.root, input_fn=lambda _p: self.fail("unexpected owner prompt"))
        after = {p.name: session.sha(p) for p in self.root.glob("*.json") if p.name != "d1_eod_fixture_marker.json"}
        self.assertEqual(before, after)
        self.assertEqual(len(result["decisions"]), 2)

    def test_interrupted_complete_write_recovers_and_incomplete_write_blocks(self):
        verified = session.verify_evidence()
        complete = session.build_record("policy", "APPROVE", "ISOLATED TEST OWNER", "fixture rationale", verified, fixture=True)
        pending = self.root / "d1_eod_policy_acceptance_v100.json.pending"
        pending.write_bytes((json.dumps(complete, sort_keys=True, indent=2) + "\n").encode("ascii"))
        result = self.run_session(fixture_root=self.root, input_fn=self.inputs(
            "ISOLATED TEST OWNER", "APPROVE SOURCE_QUALIFICATION", "source rationale"))
        self.assertEqual(result["decisions"][0]["status"], "INTERRUPTED_OWNER_DECISION_RECOVERED")

        other = self.base / (self.root.name + "_incomplete")
        other.mkdir()
        (other / "d1_eod_fixture_marker.json").write_text(json.dumps({"fixture_only": True, "path": other.name}))
        bad = dict(complete)
        bad["rationale"] = ""
        (other / "d1_eod_policy_acceptance_v100.json.pending").write_text(json.dumps(bad))
        with self.assertRaises(session.DecisionBlocked):
            self.run_session(fixture_root=other, input_fn=lambda _p: self.fail("must not prompt for corrupt pending record"))
        self.assertTrue((other / "d1_eod_policy_acceptance_v100.json.pending").exists())
        for path in other.iterdir():
            path.unlink()
        other.rmdir()


if __name__ == "__main__":
    unittest.main()
