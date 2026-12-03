from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import shutil
import tempfile
import unittest
import uuid

from tools.workflow.governance import signalforge_admin_decision_registry_v100 as v100
from tools.workflow.governance import signalforge_admin_registry_deferral_candidate_v101 as candidate


REPO = Path(__file__).resolve().parents[1]
FIXTURE_BASE = Path(tempfile.gettempdir()) / ".isolated/signalforge_admin_registry_deferral_v101"


def new_fixture(prefix: str) -> Path:
    FIXTURE_BASE.mkdir(parents=True, exist_ok=True)
    path = FIXTURE_BASE / f"{prefix}_{uuid.uuid4().hex}"
    path.mkdir()
    return path


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")


def reseal(record):
    record["record_sha256"] = None
    record["record_sha256"] = candidate.digest(record)
    return record


def owner_auth(*, reason="Prioritize the bounded June 27 recovery decision.", target=candidate.NEXT_GATE,
               identity="Tony Greener", head=candidate.EXPECTED_HEAD):
    body = {
        "record_type": "SIGNALFORGE_OWNER_GOVERNANCE_DECISION",
        "decision_id": "SG-OWNER-DEFER-JOURNAL-GATE-FIXTURE-0001",
        "decision": "DEFER",
        "decision_type": "ADMIN_GATE_DEFERRAL",
        "owner": {"full_identity": identity, "stable_owner_identifier": identity},
        "authority": {
            "charter_sha256": "c9c061e368e6fbe6141db0cfbfeacff272a57a6cd1ebab4568e1fcb426c9042f",
            "adoption_file_sha256": "f6466a54f4fbd9c5b7befd6508fb2dbb03bdf02675428e10b2d92d6d58e5a085",
            "adoption_record_sha256": "5aadbad815d10318926c39e862a582dd9d8f1227bdefd2f5cdee2cc958e121af",
        },
        "decided_at_utc": "2026-10-27T12:00:00Z",
        "scope": {
            "owner_identity": identity,
            "operation": "DEFER_ACTIVE_ADMIN_GATE",
            "registry_sequence": candidate.EXPECTED_SEQUENCE,
            "registry_head_sha256": head,
            "active_gate": candidate.ACTIVE_GATE,
            "successor_gate": target,
            "reason": reason,
            "policy_identity": dict(candidate.POLICY_IDENTITY),
            "reconsideration_condition": "After the bounded June 27 recovery gate is closed or formally blocked.",
            "phase_journal_activation": False,
            "production_authority": False,
            "permit_issuance": False,
            "lease_creation": False,
            "historical_reconstruction": False,
        },
        "record_sha256": None,
    }
    return reseal(body)


def implementation_auth(*, owner="Tony Greener", production_write=False):
    body = {
        "record_type": "SIGNALFORGE_OWNER_GOVERNANCE_DECISION",
        "decision_id": "SG-OWNER-DEFERRAL-IMPLEMENTATION-FIXTURE-0001",
        "decision": "APPROVE",
        "decision_type": "ADMIN_GOVERNANCE_IMPLEMENTATION_AUTHORIZATION",
        "owner": {"full_identity": owner, "stable_owner_identifier": owner},
        "decided_at_utc": "2026-10-27T12:00:00Z",
        "scope": {"operation": "DEVELOP_AND_TEST_ADMIN_GATE_DEFERRAL_V101",
                  "production_registry_write": production_write},
        "record_sha256": None,
    }
    return reseal(body)


def protected_hashes():
    inventory = json.loads((REPO / "artifacts/current_run/sustain103_exceptional_successor_production_qualification_v103/protected_state_inventory_v103.json").read_text())
    rows = inventory["workflow_source_of_truth_files"] + inventory["trading_workflow_files"] + inventory["admin_registry"]["records"]
    return {row["path"]: hashlib.sha256((REPO / row["path"]).read_bytes()).hexdigest() for row in rows}


class DeferralFixture(unittest.TestCase):
    def setUp(self):
        self.fixture = new_fixture("case")
        self.addCleanup(shutil.rmtree, self.fixture, ignore_errors=True)
        candidate.initialize_fixture(self.fixture, repo=REPO)
        self.owner = owner_auth()
        self.impl = implementation_auth()
        self.reason = self.owner["scope"]["reason"]
        self.reconsider = self.owner["scope"]["reconsideration_condition"]

    def append(self, **kwargs):
        return candidate.append_fixture_deferral(
            self.fixture, kwargs.pop("owner", self.owner), kwargs.pop("implementation", self.impl),
            reason=kwargs.pop("reason", self.reason), reconsideration_condition=kwargs.pop("reconsider", self.reconsider),
            repo=REPO, **kwargs,
        )


class TestDeferralCandidate(DeferralFixture):
    def test_deferral_preserves_18_event_prefix_and_remains_unaccepted(self):
        before = protected_hashes()
        before_bytes = {p.name: p.read_bytes() for p in (REPO / "workflow/governance/decision_registry_v100").glob("*.json")}
        result = self.append()
        after_bytes = {p.name: p.read_bytes() for p in (REPO / "workflow/governance/decision_registry_v100").glob("*.json")}
        self.assertEqual(before_bytes, after_bytes)
        self.assertEqual(before, protected_hashes())
        self.assertEqual(result["event_count"], 24)
        self.assertEqual(result["deferred_gate"], candidate.ACTIVE_GATE)
        self.assertEqual(result["deferred_status"], "DEFERRED_NOT_ACCEPTED")
        self.assertEqual(result["next_gate"], candidate.NEXT_GATE)
        self.assertFalse(result["phase_journal_activation"])
        self.assertNotIn("MARK_ACCEPTED", [event["event_type"] for event in result["events"]])
        self.assertEqual(result["pending_write_count"], 0)

    def test_exact_duplicate_is_idempotent_and_changed_decision_conflicts(self):
        first = self.append()
        second = self.append()
        self.assertEqual(first["head_sha256"], second["head_sha256"])
        changed = owner_auth(reason="Changed deferral reason.")
        with self.assertRaisesRegex(candidate.DeferralError, "CONFLICTING_FIXTURE_AUTHORIZATION"):
            self.append(owner=changed, reason=changed["scope"]["reason"])

    def test_wrong_owner_stale_head_and_arbitrary_successor_are_rejected(self):
        with self.assertRaisesRegex(candidate.DeferralError, "OWNER_IDENTITY_MISMATCH"):
            self.append(owner=owner_auth(identity="Not Tony"))
        with self.assertRaisesRegex(candidate.DeferralError, "OWNER_DEFERRAL_SCOPE_MISMATCH"):
            self.append(owner=owner_auth(head="0" * 64))
        with self.assertRaisesRegex(candidate.DeferralError, "OWNER_DEFERRAL_SCOPE_MISMATCH"):
            self.append(owner=owner_auth(target="ADMIN_UNRELATED_GATE"))

    def test_wrong_decision_type_reason_policy_and_reconsideration_fail_closed(self):
        bad = owner_auth()
        bad["decision"] = "APPROVE"
        reseal(bad)
        with self.assertRaisesRegex(candidate.DeferralError, "DEFERRAL_DECISION_REQUIRED"):
            self.append(owner=bad)
        with self.assertRaisesRegex(candidate.DeferralError, "DEFERRAL_RATIONALE_OR_RECONSIDERATION_REQUIRED"):
            self.append(owner=owner_auth(reason=""), reason="")
        wrong_policy = owner_auth()
        wrong_policy["scope"]["policy_identity"]["status"] = "ACCEPTED"
        reseal(wrong_policy)
        with self.assertRaisesRegex(candidate.DeferralError, "OWNER_DEFERRAL_SCOPE_MISMATCH"):
            self.append(owner=wrong_policy)
        missing_reconsideration = owner_auth()
        missing_reconsideration["scope"]["reconsideration_condition"] = ""
        reseal(missing_reconsideration)
        with self.assertRaisesRegex(candidate.DeferralError, "OWNER_DEFERRAL_SCOPE_MISMATCH"):
            self.append(owner=missing_reconsideration)

    def test_wrong_implementation_authority_and_production_write_flag_rejected(self):
        with self.assertRaisesRegex(candidate.DeferralError, "IMPLEMENTATION_AUTHORIZATION_SCOPE_INVALID"):
            self.append(implementation=implementation_auth(production_write=True))
        with self.assertRaisesRegex(candidate.DeferralError, "IMPLEMENTATION_AUTHORIZATION_SCOPE_INVALID"):
            self.append(implementation=implementation_auth(owner="Different Owner"))

    def test_corrupted_owner_authorization_digest_is_rejected(self):
        bad = owner_auth()
        bad["record_sha256"] = "0" * 64
        with self.assertRaisesRegex(candidate.DeferralError, "OWNER_DECISION_HASH_INVALID"):
            self.append(owner=bad)
        wrong_charter = owner_auth()
        wrong_charter["authority"]["charter_sha256"] = "0" * 64
        reseal(wrong_charter)
        with self.assertRaisesRegex(candidate.DeferralError, "CHARTER_AUTHORITY_BINDING_MISMATCH"):
            self.append(owner=wrong_charter)

    def test_interrupted_pending_and_post_publish_operations_resume_idempotently(self):
        for stage in ("after_pending_fsync_22", "after_publish_22"):
            fixture = new_fixture("interrupt")
            self.addCleanup(shutil.rmtree, fixture, ignore_errors=True)
            candidate.initialize_fixture(fixture, repo=REPO)
            fired = {"done": False}
            def inject(current):
                if current == stage and not fired["done"]:
                    fired["done"] = True
                    raise RuntimeError("simulated interruption")
            with self.assertRaisesRegex(RuntimeError, "simulated interruption"):
                candidate.append_fixture_deferral(fixture, self.owner, self.impl, reason=self.reason,
                                                   reconsideration_condition=self.reconsider, repo=REPO, inject=inject)
            resumed = candidate.append_fixture_deferral(fixture, self.owner, self.impl, reason=self.reason,
                                                        reconsideration_condition=self.reconsider, repo=REPO)
            repeated = candidate.append_fixture_deferral(fixture, self.owner, self.impl, reason=self.reason,
                                                         reconsideration_condition=self.reconsider, repo=REPO)
            self.assertEqual(resumed["head_sha256"], repeated["head_sha256"])
            self.assertEqual(resumed["event_count"], 24)

    def test_concurrent_duplicate_deferrals_publish_one_identical_chain(self):
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self.append(), range(2)))
        self.assertEqual(results[0]["head_sha256"], results[1]["head_sha256"])
        self.assertEqual(candidate.verify_fixture_deferral(self.fixture, self.owner, self.impl, reason=self.reason,
                                                           reconsideration_condition=self.reconsider, repo=REPO)["event_count"], 24)

    def test_corrupt_published_event_or_pending_record_is_rejected_and_preserved(self):
        self.append()
        path = next(self.fixture.glob("00000022_*.json"))
        raw = path.read_bytes()
        path.write_bytes(raw.replace(b"DEFER", b"BREAK", 1))
        with self.assertRaisesRegex(candidate.DeferralError, "DEFERRAL_EVENT_NOT_CANONICAL|DEFERRAL_EVENT_BINDING_MISMATCH"):
            candidate.verify_fixture_deferral(self.fixture, self.owner, self.impl, reason=self.reason,
                                               reconsideration_condition=self.reconsider, repo=REPO)

        fixture = new_fixture("pending_corrupt")
        self.addCleanup(shutil.rmtree, fixture, ignore_errors=True)
        candidate.initialize_fixture(fixture, repo=REPO)
        def stop(stage):
            if stage == "after_pending_fsync_19":
                raise RuntimeError("stop")
        with self.assertRaises(RuntimeError):
            candidate.append_fixture_deferral(fixture, self.owner, self.impl, reason=self.reason,
                                              reconsideration_condition=self.reconsider, repo=REPO, inject=stop)
        pending = next(fixture.glob(".pending-*.json"))
        pending.write_bytes(b"corrupt pending")
        with self.assertRaisesRegex(candidate.DeferralError, "PENDING_DEFERRAL_EVENT_CORRUPT"):
            candidate.append_fixture_deferral(fixture, self.owner, self.impl, reason=self.reason,
                                              reconsideration_condition=self.reconsider, repo=REPO)
        self.assertTrue(pending.exists())

    def test_canonical_registry_root_and_nonisolated_path_are_never_write_targets(self):
        with self.assertRaisesRegex(candidate.DeferralError, "FIXTURE_ROOT_MUST_BE_UNDER_DEDICATED_ISOLATED_DIRECTORY"):
            candidate.append_fixture_deferral(REPO / "workflow/governance/decision_registry_v100", self.owner, self.impl,
                                              reason=self.reason, reconsideration_condition=self.reconsider, repo=REPO)
        with self.assertRaisesRegex(candidate.DeferralError, "FIXTURE_ROOT_MUST_BE_UNDER_DEDICATED_ISOLATED_DIRECTORY"):
            candidate.append_fixture_deferral(REPO / "artifacts/current_run/not_isolated", self.owner, self.impl,
                                              reason=self.reason, reconsideration_condition=self.reconsider, repo=REPO)


if __name__ == "__main__":
    unittest.main()
