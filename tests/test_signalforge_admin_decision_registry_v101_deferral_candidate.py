"""Successor regression for registry existence after accepted bootstrap.

The accepted v100 test source is hash-bound by the active administrative
registry, so its obsolete pre-genesis assertion is preserved byte-for-byte.
This isolated successor test verifies the intended invariant instead.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

from test_signalforge_admin_decision_registry_v100 import PROTECTED, REPO, RegistryFixture, sha
from tools.workflow.governance import signalforge_admin_decision_registry_v100 as registry


class TestExistingRegistryPreservation(RegistryFixture):
    def test_fixture_events_do_not_change_workflow_sources_or_existing_registry(self):
        before_workflow = {str(path): sha(path.read_bytes()) for path in PROTECTED}
        live_root = REPO / "workflow/governance/decision_registry_v100"
        before_state = registry.verify_registry(live_root, self.authority, repo=REPO)
        before_events = {
            path.name: path.read_bytes()
            for path in live_root.glob("[0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]_*.json")
        }

        self.complete_supplement_gate()

        after_workflow = {str(path): sha(path.read_bytes()) for path in PROTECTED}
        after_state = registry.verify_registry(live_root, self.authority, repo=REPO)
        after_events = {
            path.name: path.read_bytes()
            for path in live_root.glob("[0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]_*.json")
        }
        self.assertEqual(before_workflow, after_workflow)
        self.assertEqual(before_state["event_count"], 18)
        self.assertEqual(before_state["head_sha256"], after_state["head_sha256"])
        self.assertEqual(before_state["pending_write_count"], 0)
        self.assertEqual(after_state["pending_write_count"], 0)
        self.assertEqual(before_events, after_events)


if __name__ == "__main__":
    import unittest
    unittest.main()
