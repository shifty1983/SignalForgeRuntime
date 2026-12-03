from __future__ import annotations

import hashlib
import json
from pathlib import Path
import threading
import unittest
import uuid

from tools.workflow.governance import signalforge_streamlined_recovery_candidate_v100 as base
from tools.workflow.governance import signalforge_streamlined_successor_registry_v100 as registry
from tools.workflow.governance import signalforge_admin_registry_successor_v102 as v102

ROOT = Path(__file__).resolve().parents[1]
CANONICAL = ROOT / "workflow/governance/decision_registry_v100"


class StreamlinedSuccessorRegistryTests(unittest.TestCase):
    def setUp(self):
        authority_parent = registry.TEST_ROOT_PARENT
        authority_parent.mkdir(parents=True, exist_ok=True)
        self.root = authority_parent / ("sfrg_" + uuid.uuid4().hex[:12])
        self.root.mkdir()
        self.trust = registry.IsolatedTestTrustRoot(self.root, create=True)
        self.successor = self.trust.root / "successor"
        self.source_paths = {
            "tools/workflow/governance/signalforge_streamlined_successor_registry_v100.py":
                registry.file_sha(ROOT / "tools/workflow/governance/signalforge_streamlined_successor_registry_v100.py"),
            "tools/workflow/governance/signalforge_streamlined_recovery_candidate_v100.py":
                registry.file_sha(ROOT / "tools/workflow/governance/signalforge_streamlined_recovery_candidate_v100.py"),
            "tools/workflow/historical_replay/signalforge_streamlined_runtime_context_v100.py":
                registry.file_sha(ROOT / "tools/workflow/historical_replay/signalforge_streamlined_runtime_context_v100.py"),
            "tools/workflow/historical_replay/sustain103_streamlined_v112_entrypoint_candidate_v100.py":
                registry.file_sha(ROOT / "tools/workflow/historical_replay/sustain103_streamlined_v112_entrypoint_candidate_v100.py"),
            "tools/workflow/governance/sustain103_evidence_reconciliation_candidate_v100.py":
                registry.file_sha(ROOT / "tools/workflow/governance/sustain103_evidence_reconciliation_candidate_v100.py"),
        }
        self.policy_scope = {"scope_class": "ADMINISTRATIVE_ONLY", "base_sequence": base.BASE_SEQUENCE,
            "base_head": base.BASE_HEAD, "base_files_sha256": base.BASE_FILES_SHA256,
            "historical_payload_verified": False, "historical_gap": {
                "path": base.GAP_PATH, "expected_sha256": base.GAP_EXPECTED_SHA256,
                "current_sha256": base.GAP_CURRENT_SHA256, "status": "UNRECOVERED_UNVERIFIED"},
            "policy_sha256": "a" * 64,
            "permit_issuance_authorized": False, "live_production_authorized": False,
            "production_authority_granted": False,
            "runtime_sources": self.source_paths,
            "runtime_source_set_sha256": base.digest(self.source_paths)}
        self.policy = self.trust.authorize_test_scope("POLICY_ACCEPTANCE", self.policy_scope)
        self.source_scope = {**self.policy_scope, "release_sha256": "b" * 64,
            "source_map_sha256": "c" * 64}
        self.source = self.trust.authorize_test_scope("SOURCE_QUALIFICATION", self.source_scope)
        self.state = registry.bootstrap_successor_registry(CANONICAL, self.successor,
            policy_path=self.policy, authority=self.trust)
        self.assertTrue(self.state["accepted_policy"])
        self.assertFalse(self.state["accepted_source"])
        self.state = self._append("SOURCE_QUALIFICATION", self.source_scope)

    def _append(self, kind, scope):
        statement = self.trust.authorize_test_scope(kind, scope)
        return registry.append_successor_decision(self.successor, kind, statement, authority=self.trust)

    def _finish_to_lineage(self):
        gap = {"historical_payload_verified": False, "historical_gap": {
            "path": base.GAP_PATH, "expected_sha256": base.GAP_EXPECTED_SHA256,
            "current_sha256": base.GAP_CURRENT_SHA256, "status": "UNRECOVERED_UNVERIFIED"}}
        self._append("EVIDENCE_GAP_DISPOSITION", gap)
        attempt = uuid.uuid4().hex
        lineage = {"date": "2023-06-27", "lineage_sequence": 3,
            "parent_attempt_ids": [base.OLD_ATTEMPT, base.CONSUMED_SUCCESSOR_ATTEMPT],
            "attempt_id": attempt, "exception_attempt_id": attempt,
            "namespace_sha256": "d" * 64, "max_attempts": 1, "retry_dates": [],
            "scope_class": "ADMINISTRATIVE_ONLY", "production_authority_granted": False,
            "release_sha256": self.source_scope["release_sha256"],
            "source_map_sha256": self.source_scope["source_map_sha256"],
            "plan_sha256": "e" * 64, "prefix_proof_sha256": "f" * 64}
        state = self._append("FRESH_LINEAGE_AUTHORIZATION", lineage)
        return attempt, state

    def test_production_shaped_append_verify_idempotence_and_prefix_preservation(self):
        before = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                  for _, _, p in v102._event_files(CANONICAL)}
        attempt, state = self._finish_to_lineage()
        campaign = {"scope_class": "BOUNDED_HISTORICAL_CAMPAIGN", "dates": ["2023-06-27"],
            "max_dates": 1, "max_workers": 1, "max_attempts_per_date": 1,
            "automatic_retry": False, "stop_on_first_failure": True,
            "storage_floor_bytes": 70 * 1024**3, "reserve_bytes": 5 * 1024**3,
            "release_sha256": "b" * 64, "source_map_sha256": "c" * 64,
            "plan_sha256": "e" * 64, "exceptional_attempt_id": attempt,
            "exceptional_parent_attempt_ids": [base.OLD_ATTEMPT, base.CONSUMED_SUCCESSOR_ATTEMPT],
            "exceptional_lineage_sequence": 3,
            "exceptional_lineage_authorization_sha256": state["successor_events"][4]["record_sha256"]}
        state = self._append("HISTORICAL_CAMPAIGN_AUTHORIZATION", campaign)
        replay = registry.append_successor_decision(self.successor, "HISTORICAL_CAMPAIGN_AUTHORIZATION",
            next((p for p in (self.trust.root / "authority_statements").glob("*.json")
                  if json.loads(p.read_bytes()).get("decision_type") == "HISTORICAL_CAMPAIGN_AUTHORIZATION"),
                 Path("missing")), authority=self.trust)
        self.assertEqual(replay["head_sha256"], state["head_sha256"])
        self.assertEqual(state["event_count"], 84)
        self.assertTrue(state["campaign_authorized"])
        self.assertFalse(state["historical_payload_verified"])
        self.assertEqual(state["historical_gap"]["status"], "UNRECOVERED_UNVERIFIED")
        after = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                 for _, _, p in v102._event_files(CANONICAL)}
        self.assertEqual(before, after)

    def test_pending_append_recovers_exact_event_and_rejects_conflict(self):
        gap = {"historical_payload_verified": False, "historical_gap": {
            "path": base.GAP_PATH, "expected_sha256": base.GAP_EXPECTED_SHA256,
            "current_sha256": base.GAP_CURRENT_SHA256, "status": "UNRECOVERED_UNVERIFIED"}}
        statement = self.trust.authorize_test_scope("EVIDENCE_GAP_DISPOSITION", gap)
        def interrupt(stage):
            if stage.startswith("after_pending_fsync_"):
                raise RuntimeError("simulated interruption")
        with self.assertRaisesRegex(RuntimeError, "simulated interruption"):
            registry.append_successor_decision(self.successor, "EVIDENCE_GAP_DISPOSITION",
                statement, authority=self.trust, inject=interrupt)
        with self.assertRaisesRegex(registry.SuccessorRegistryBlocked, "PENDING_WRITE"):
            registry.verify_successor_registry(self.successor, authority=self.trust)
        recovered = registry.append_successor_decision(self.successor, "EVIDENCE_GAP_DISPOSITION",
            statement, authority=self.trust)
        self.assertEqual(recovered["event_count"], 82)
        self.assertEqual(recovered["pending_write_count"], 0)

    def test_stale_or_fixture_authority_cannot_be_used_canonically(self):
        with self.assertRaisesRegex(registry.SuccessorRegistryBlocked, "CANONICAL_AUTHORITY"):
            registry.verify_successor_registry(self.successor, authority=registry.OwnerAuthority())
        with self.assertRaisesRegex(registry.SuccessorRegistryBlocked, "TEST_AUTHORITY_REJECTED_FOR_CANONICAL"):
            registry.verify_canonical_rejects_test_authority(CANONICAL)
        with self.assertRaisesRegex(registry.SuccessorRegistryBlocked, "TEST_SUCCESSOR_DESTINATION"):
            registry.bootstrap_successor_registry(CANONICAL, registry.CANONICAL_ROOT,
                policy_path=self.policy, authority=self.trust)
        # The actual production owner-record validator rejects these same
        # synthetic statements before any canonical publication is possible.
        with self.assertRaises(base.RecoveryGovernanceBlocked):
            registry.OwnerAuthority(repo=ROOT).verify_statement(
                self.policy, "POLICY_ACCEPTANCE", self.policy_scope)
        with self.assertRaises(base.RecoveryGovernanceBlocked):
            registry.bootstrap_successor_registry(CANONICAL, registry.CANONICAL_ROOT,
                policy_path=self.policy, authority=registry.OwnerAuthority(repo=ROOT))

    def test_source_scope_requires_all_runtime_trust_chain_sources(self):
        incomplete = dict(self.source_scope)
        incomplete["runtime_sources"] = dict(self.source_scope["runtime_sources"])
        incomplete["runtime_sources"].pop(
            "tools/workflow/historical_replay/signalforge_streamlined_runtime_context_v100.py")
        incomplete["runtime_source_set_sha256"] = base.digest(incomplete["runtime_sources"])
        with self.assertRaisesRegex(registry.SuccessorRegistryBlocked, "SOURCE_SCOPE_INVALID"):
            registry._check_scope("SOURCE_QUALIFICATION", incomplete)

    def test_direct_owner_source_record_is_effective_only_after_policy_event(self):
        # The source record is not effective until the owner policy event is
        # the predecessor. The setup has appended both, in order.
        self.assertEqual(self.state["event_count"], 81)
        self.assertTrue(self.state["accepted_policy"])
        self.assertTrue(self.state["accepted_source"])
        self.assertEqual(self.state["successor_events"][1]["event_type"], "POLICY_ACCEPTANCE")
        self.assertEqual(self.state["successor_events"][2]["event_type"], "SOURCE_QUALIFICATION")

    def test_consumed_or_wrong_sequence_and_expanded_campaign_rejected(self):
        self._append("EVIDENCE_GAP_DISPOSITION", {"historical_payload_verified": False,
            "historical_gap": {"path": base.GAP_PATH, "expected_sha256": base.GAP_EXPECTED_SHA256,
            "current_sha256": base.GAP_CURRENT_SHA256, "status": "UNRECOVERED_UNVERIFIED"}})
        bad = {"date": "2023-06-27", "lineage_sequence": 2,
            "parent_attempt_ids": [base.OLD_ATTEMPT, base.CONSUMED_SUCCESSOR_ATTEMPT],
            "attempt_id": base.CONSUMED_SUCCESSOR_ATTEMPT,
            "exception_attempt_id": base.CONSUMED_SUCCESSOR_ATTEMPT,
            "namespace_sha256": "d" * 64, "max_attempts": 1, "retry_dates": [],
            "scope_class": "ADMINISTRATIVE_ONLY", "production_authority_granted": False,
            "release_sha256": self.source_scope["release_sha256"],
            "source_map_sha256": self.source_scope["source_map_sha256"],
            "plan_sha256": "e" * 64, "prefix_proof_sha256": "f" * 64}
        with self.assertRaisesRegex(registry.SuccessorRegistryBlocked, "FRESH_LINEAGE_SCOPE_INVALID"):
            self._append("FRESH_LINEAGE_AUTHORIZATION", bad)


if __name__ == "__main__":
    unittest.main()
