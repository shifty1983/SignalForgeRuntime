from __future__ import annotations

import hashlib
import json
from pathlib import Path
import shutil
import time
import unittest
import uuid

from tools.workflow.governance import signalforge_streamlined_recovery_candidate_v100 as base
from tools.workflow.governance import signalforge_streamlined_successor_registry_v100 as registry
from tools.workflow.governance import signalforge_streamlined_owner_acceptance_v101 as session
from tools.workflow.governance import signalforge_admin_registry_successor_v102 as v102

ROOT = Path(__file__).resolve().parents[1]
CANONICAL = ROOT / "workflow/governance/decision_registry_v100"
RELEASE_DIR = ROOT / "artifacts/current_run/signalforge_streamlined_recovery_release_v100"


def sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def make_release() -> session.ReleaseEvidence:
    candidates = {
        "tools/workflow/governance/signalforge_streamlined_successor_registry_v100.py",
        "tools/workflow/governance/signalforge_streamlined_recovery_candidate_v100.py",
        "tools/workflow/governance/sustain103_evidence_reconciliation_candidate_v100.py",
        "tools/workflow/historical_replay/signalforge_streamlined_runtime_context_v100.py",
        "tools/workflow/historical_replay/sustain103_streamlined_v112_entrypoint_candidate_v100.py",
        "docs/governance/signalforge_streamlined_recovery_amendment_candidate_v100.md",
    }
    source_map = {p: sha(ROOT / p) for p in sorted(candidates)}
    refs = {
        "release_zip": RELEASE_DIR / "signalforge_streamlined_historical_recovery_v100.zip",
        "release_manifest": RELEASE_DIR / "release_manifest.json",
        "source_inventory": RELEASE_DIR / "source_inventory.json",
        "validation_report": RELEASE_DIR / "validation_report.json",
        "technical_review": RELEASE_DIR / "independent_technical_review.md",
        "freeze_record": RELEASE_DIR / "freeze_record.json",
        "owner_review_guide": RELEASE_DIR / "owner_review_guide.md",
    }
    evidence_hashes = dict(source_map)
    evidence_hashes.update({p.resolve().relative_to(ROOT).as_posix(): sha(p) for p in refs.values()})
    inv = json.loads(refs["source_inventory"].read_bytes())
    man = json.loads(refs["release_manifest"].read_bytes())
    return session.ReleaseEvidence(
        release_dir=RELEASE_DIR, zip_path=refs["release_zip"], zip_sha256=sha(refs["release_zip"]),
        release_manifest=man, release_manifest_sha256=man["release_manifest_sha256"],
        source_inventory=inv, source_inventory_sha256=inv["source_inventory_sha256"],
        source_inventory_physical_sha256=sha(refs["source_inventory"]),
        source_map=source_map,
        validation_report_sha256=sha(refs["validation_report"]),
        technical_review_sha256=sha(refs["technical_review"]),
        amendment_path="docs/governance/signalforge_streamlined_recovery_amendment_candidate_v100.md",
        evidence_hashes=evidence_hashes)


class StreamlinedOwnerAcceptanceSessionTests(unittest.TestCase):
    def setUp(self):
        registry.TEST_ROOT_PARENT.mkdir(parents=True, exist_ok=True)
        self.root = registry.TEST_ROOT_PARENT / ("owner_session_" + uuid.uuid4().hex[:10])
        self.root.mkdir()
        self.addCleanup(self._cleanup)
        self.trust = registry.IsolatedTestTrustRoot(self.root, create=True)
        fixture_parent = ROOT / "artifacts/current_run/.isolated"
        fixture_parent.mkdir(parents=True, exist_ok=True)
        self.owner_fixture = fixture_parent / ("stream_owner_" + uuid.uuid4().hex[:8])
        self.owner_fixture.mkdir()
        (self.owner_fixture / "streamlined_fixture_marker.json").write_bytes(
            base.canonical({**base.FIXTURE_MARKER, "fixture_id": self.owner_fixture.name}) + b"\n")
        self.addCleanup(self._cleanup_owner_fixture)
        self.base_registry = self.root / "base_registry"
        self.base_registry.mkdir()
        for _, _, source in v102._event_files(CANONICAL):
            shutil.copyfile(source, self.base_registry / source.name)
        self.successor = self.root / "successor_registry"
        self.release = make_release()
        self.policy_scope, self.source_scope, self.evidence_hashes = session.build_scopes(self.release)

    def _cleanup(self):
        if self.root.exists() and self.root.resolve().is_relative_to(registry.TEST_ROOT_PARENT.resolve()):
            for attempt in range(3):
                try:
                    shutil.rmtree(self.root)
                    return
                except PermissionError:
                    if attempt == 2:
                        print(f"TEST_FIXTURE_RETAINED_LOCKED: {self.root}")
                    else:
                        time.sleep(0.1)

    def _cleanup_owner_fixture(self):
        if self.owner_fixture.exists() and self.owner_fixture.resolve().is_relative_to(
                (ROOT / "artifacts/current_run/.isolated").resolve()):
            for attempt in range(3):
                try:
                    shutil.rmtree(self.owner_fixture)
                    return
                except PermissionError:
                    if attempt == 2:
                        print(f"TEST_FIXTURE_RETAINED_LOCKED: {self.owner_fixture}")
                    else:
                        time.sleep(0.1)

    def _run(self, inputs):
        values = iter(inputs)
        return session.run_acceptance_session(
            release=self.release, policy_scope=self.policy_scope, source_scope=self.source_scope,
            evidence_hashes=self.evidence_hashes, source_registry=self.base_registry,
            successor_registry=self.successor, authority=self.trust, repo=ROOT,
            input_fn=lambda _prompt: next(values), rationale_fn=lambda kind: "fixture review " + kind,
            decision_fixture_root=self.owner_fixture)

    def test_owner_approves_both_records_and_registry_accepts_in_order(self):
        result = self._run(["FIXTURE_OWNER_NOT_HUMAN", "APPROVE POLICY_ACCEPTANCE",
                            "FIXTURE_OWNER_NOT_HUMAN", "APPROVE SOURCE_QUALIFICATION"])
        self.assertEqual(result["decision"], "POLICY_AND_SOURCE_ACCEPTED")
        self.assertEqual(result["registry_sequence"], 81)
        self.assertFalse(result["production_authority_granted"])
        self.assertFalse(result["historical_payload_verified"])
        state = registry.verify_successor_registry(self.successor, authority=self.trust)
        self.assertEqual([x["event_type"] for x in state["successor_events"][:3]],
                         ["REGISTRY_EPOCH_MIGRATION", "POLICY_ACCEPTANCE", "SOURCE_QUALIFICATION"])
        self.assertEqual(len(v102._event_files(self.base_registry)), base.BASE_SEQUENCE)
        for decision_path in (Path(result["policy_decision"]["path"]),
                              Path(result["source_decision"]["path"])):
            record = json.loads(decision_path.read_bytes())
            self.assertEqual(record["record_sha256"], base.digest({**record, "record_sha256": None}))
            self.assertEqual(sha(decision_path), registry.file_sha(decision_path))

    def test_policy_rejection_records_choice_without_registry_mutation(self):
        result = self._run(["FIXTURE_OWNER_NOT_HUMAN", "REJECT POLICY_ACCEPTANCE"])
        self.assertEqual(result["decision"], "POLICY_REJECTED")
        self.assertFalse(result["registry_changed"])
        self.assertFalse(self.successor.exists())
        record = base.verify_fixture_owner_decision(Path(result["policy_decision"]["path"]),
                                                     fixture=self.owner_fixture,
                                                     decision_type="POLICY_ACCEPTANCE")
        self.assertEqual(record["decision"], "REJECT")

    def test_source_rejection_leaves_policy_accepted_but_source_unaccepted(self):
        result = self._run(["FIXTURE_OWNER_NOT_HUMAN", "APPROVE POLICY_ACCEPTANCE",
                            "FIXTURE_OWNER_NOT_HUMAN", "REJECT SOURCE_QUALIFICATION"])
        self.assertEqual(result["decision"], "POLICY_ACCEPTED_SOURCE_REJECTED")
        self.assertEqual(result["registry_sequence"], 80)
        state = registry.verify_successor_registry(self.successor, authority=self.trust)
        self.assertTrue(state["accepted_policy"])
        self.assertFalse(state["accepted_source"])
        self.assertEqual(state["successor_events"][-1]["event_type"], "POLICY_ACCEPTANCE")

    def test_accepted_session_replay_is_idempotent_and_does_not_prompt(self):
        self._run(["FIXTURE_OWNER_NOT_HUMAN", "APPROVE POLICY_ACCEPTANCE",
                   "FIXTURE_OWNER_NOT_HUMAN", "APPROVE SOURCE_QUALIFICATION"])
        before = {p.name: sha(p) for _, _, p in v102._event_files(self.successor)}
        def unexpected(_prompt):
            self.fail("accepted decisions must be reused without another owner prompt")
        result = session.run_acceptance_session(
            release=self.release, policy_scope=self.policy_scope, source_scope=self.source_scope,
            evidence_hashes=self.evidence_hashes, source_registry=self.base_registry,
            successor_registry=self.successor, authority=self.trust, repo=ROOT,
            input_fn=unexpected, decision_fixture_root=self.owner_fixture)
        self.assertEqual(result["decision"], "POLICY_AND_SOURCE_ACCEPTED")
        self.assertEqual(before, {p.name: sha(p) for _, _, p in v102._event_files(self.successor)})

    def test_frozen_v100_zip_is_rejected_after_included_source_changed(self):
        with self.assertRaisesRegex(session.OwnerAcceptanceBlocked,
                                    "INSTALLED_SOURCE_HASH_MISMATCH:"):
            session.verify_release(RELEASE_DIR)

    def test_accepted_v112_anchor_matches_owner_record_and_registry_lifecycle(self):
        inventory = json.loads((RELEASE_DIR / "source_inventory.json").read_bytes())
        session._verify_accepted_v112_anchor(ROOT, inventory)

    def test_accepted_v112_anchor_rejects_stale_head_and_changed_dependency(self):
        inventory = json.loads((RELEASE_DIR / "source_inventory.json").read_bytes())
        stale = json.loads(json.dumps(inventory))
        stale["accepted_v112_decision"]["registry_head_sha256"] = "0" * 64
        with self.assertRaisesRegex(session.OwnerAcceptanceBlocked,
                                    "V112_ACCEPTED_REGISTRY_PREDECESSOR_INVALID"):
            session._verify_accepted_v112_anchor(ROOT, stale)
        changed = json.loads(json.dumps(inventory))
        source = next(row for row in changed["sources"]
                      if row["classification"] == "ACCEPTED_V112_DEPENDENCY")
        source["sha256"] = "0" * 64
        with self.assertRaisesRegex(session.OwnerAcceptanceBlocked,
                                    "V112_OWNER_RECORD_SCOPE_INVALID"):
            session._verify_accepted_v112_anchor(ROOT, changed)


if __name__ == "__main__":
    unittest.main()
