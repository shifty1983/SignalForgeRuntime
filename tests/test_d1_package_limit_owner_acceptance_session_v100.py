import json
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.workflow.owner_authorization import d1_package_limit_owner_acceptance_session_v100 as session


class PackageLimitOwnerSessionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        (session.ROOT / session.SESSION_PACKAGE / "fixtures").mkdir(parents=True, exist_ok=True)
        cls.verified = session.verify_evidence(session.ROOT)

    def fixture_root(self, label):
        root = session.ROOT / session.SESSION_PACKAGE / "fixtures"
        root.mkdir(parents=True, exist_ok=True)
        # Reuse the existing writable fixture root; per-test decision filenames
        # are removed individually so Windows inherited ACLs remain stable.
        for name in (session.POLICY_FILE, session.SOURCE_FILE,
                     session.POLICY_FILE + ".pending", session.SOURCE_FILE + ".pending"):
            path = root / name
            if path.exists():
                path.unlink()
        (root / "d1_package_limit_owner_fixture_marker_v100.json").write_text(
            json.dumps({"fixture_only": True, "path": root.name}), encoding="utf-8")
        return root

    @staticmethod
    def inputs(*values):
        iterator = iter(values)
        return lambda _prompt: next(iterator)

    def test_rejection_and_approval_are_separate_decisions(self):
        root = self.fixture_root("reject")
        result = session.run_session(fixture_root=root, input_fn=self.inputs(
            "ISOLATED TEST OWNER", "REJECT POLICY_ACCEPTANCE", "policy rejected in fixture",
            "ISOLATED TEST OWNER", "APPROVE SOURCE_QUALIFICATION", "source approved in fixture"))
        self.assertEqual(len(result["decisions"]), 2)
        verified = session.verify_decisions(decision_root=root, fixture=True)
        self.assertEqual(verified["policy"]["decision"], "REJECT")
        self.assertEqual(verified["source"]["decision"], "APPROVE")

    def test_tampered_bound_evidence_fails_closed(self):
        target = str(session.ROOT / "artifacts/current_run/559_d1_package_limit_modeled_fill_research_v100/D1_PACKAGE_LIMIT_MODELED_FILL_RESEARCH_V1.md")
        real_sha = session.file_sha
        def altered(path):
            value = real_sha(path)
            return "0" * 64 if str(path) == target else value
        with patch.object(session, "file_sha", side_effect=altered):
            with self.assertRaisesRegex(session.AcceptanceBlocked, "PHYSICAL_EVIDENCE_HASH_MISMATCH"):
                session.verify_evidence(session.ROOT)

    def test_duplicate_invocation_preserves_records_without_prompting(self):
        root = self.fixture_root("duplicate")
        session.run_session(fixture_root=root, input_fn=self.inputs(
            "ISOLATED TEST OWNER", "APPROVE POLICY_ACCEPTANCE", "fixture policy",
            "ISOLATED TEST OWNER", "APPROVE SOURCE_QUALIFICATION", "fixture source"))
        before = {p.name: p.read_bytes() for p in root.glob("*.json") if p.name != "d1_package_limit_owner_fixture_marker_v100.json"}
        def forbidden(_prompt):
            raise AssertionError("duplicate invocation unexpectedly prompted or published")
        repeated = session.run_session(fixture_root=root, input_fn=forbidden)
        after = {p.name: p.read_bytes() for p in root.glob("*.json") if p.name != "d1_package_limit_owner_fixture_marker_v100.json"}
        self.assertEqual(repeated["decisions"][0]["status"], "EXISTING_IMMUTABLE_DECISION_PRESERVED")
        self.assertEqual(before, after)

    def test_interrupted_pending_publication_recovers_without_replacement(self):
        root = self.fixture_root("interrupted")
        pending = root / (session.POLICY_FILE + ".pending")
        record = session.build_record("policy", "APPROVE", "ISOLATED TEST OWNER", "recovered fixture decision", self.verified, fixture=True)
        pending.write_bytes((json.dumps(record, sort_keys=True, indent=2, ensure_ascii=True) + "\n").encode("ascii"))
        result = session.run_session(fixture_root=root, input_fn=self.inputs(
            "ISOLATED TEST OWNER", "REJECT SOURCE_QUALIFICATION", "source rejected fixture"))
        self.assertEqual(result["decisions"][0]["status"], "INTERRUPTED_DECISION_RECOVERED")
        self.assertEqual(session.verify_decisions(decision_root=root, fixture=True)["policy"]["decision"], "APPROVE")

    def test_incomplete_owner_choice_is_rejected(self):
        root = self.fixture_root("incomplete")
        with self.assertRaisesRegex(session.AcceptanceBlocked, "EXPLICIT_DECISION_REQUIRED"):
            session.run_session(fixture_root=root, input_fn=self.inputs("ISOLATED TEST OWNER", "YES", "not an explicit choice"))


if __name__ == "__main__":
    unittest.main()
