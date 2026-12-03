from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import shutil
import unittest
import uuid

from tools.workflow.governance import signalforge_streamlined_recovery_candidate_v100 as candidate

ROOT = candidate.ROOT
BASE = ROOT / "workflow/governance/decision_registry_v100"
H = "a" * 64


class StreamlinedRecoveryCandidateTests(unittest.TestCase):
    def setUp(self):
        parent = ROOT / "artifacts/current_run/.isolated"
        parent.mkdir(parents=True, exist_ok=True)
        self.fixture = (parent / ("streamlined_recovery_" + uuid.uuid4().hex[:12])).resolve()
        self.fixture.mkdir()
        (self.fixture / "streamlined_fixture_marker.json").write_bytes(
            candidate.canonical({**candidate.FIXTURE_MARKER, "fixture_id": self.fixture.name}) + b"\n")
        self.registry = self.fixture / "registry"

    def tearDown(self):
        require_root = (ROOT / "artifacts/current_run/.isolated").resolve()
        if self.fixture.is_relative_to(require_root) and self.fixture.name.startswith("streamlined_recovery_"):
            shutil.rmtree(self.fixture)

    def migrate(self):
        return candidate.migrate_fixture_registry(BASE, self.registry, fixture=self.fixture)

    def append(self, kind, scope=None):
        return candidate.append_fixture_decision(
            self.registry, fixture=self.fixture, decision_type=kind, scope=scope or {})

    def qualification_scope(self):
        runtime_sources = {
            "tools/workflow/governance/sustain103_evidence_reconciliation_candidate_v100.py":
                candidate.sha_file(ROOT / "tools/workflow/governance/sustain103_evidence_reconciliation_candidate_v100.py"),
            "tools/workflow/historical_replay/sustain103_recovery_runtime_candidate_v100.py":
                candidate.sha_file(ROOT / "tools/workflow/historical_replay/sustain103_recovery_runtime_candidate_v100.py"),
        }
        return {"runtime_sources": runtime_sources,
                "runtime_source_set_sha256": candidate.digest(runtime_sources)}

    def campaign(self):
        return {"scope_class": "FIXTURE_ONLY", "dates": ["2023-06-28", "2023-06-29", "2023-06-30"],
                "max_dates": 3,
                "max_workers": 1, "max_attempts_per_date": 1, "automatic_retry": False,
                "stop_on_first_failure": True, "storage_floor_bytes": 70 * 1024**3,
                "reserve_bytes": 5 * 1024**3, "release_sha256": H,
                "source_map_sha256": H, "plan_sha256": H}

    def policy_scope(self, *, policy_sha=H):
        return {**self.qualification_scope(), "scope_class": "ADMINISTRATIVE_ONLY",
            "base_sequence": candidate.BASE_SEQUENCE, "base_head": candidate.BASE_HEAD,
            "base_files_sha256": candidate.BASE_FILES_SHA256, "historical_payload_verified": False,
            "policy_sha256": policy_sha, "permit_issuance_authorized": False,
            "live_production_authorized": False}

    def source_scope(self):
        return {**self.qualification_scope(), "scope_class": "ADMINISTRATIVE_ONLY",
            "base_sequence": candidate.BASE_SEQUENCE, "base_head": candidate.BASE_HEAD,
            "base_files_sha256": candidate.BASE_FILES_SHA256, "historical_payload_verified": False,
            "release_sha256": H, "source_map_sha256": H,
            "validation_report_sha256": H, "technical_review_sha256": H,
            "permit_issuance_authorized": False, "live_production_authorized": False}

    def complete_fixture_admin_sequence(self):
        self.migrate()
        bound = self.qualification_scope()
        policy = {**bound, "scope_class": "ADMINISTRATIVE_ONLY", "base_sequence": candidate.BASE_SEQUENCE,
            "base_head": candidate.BASE_HEAD, "base_files_sha256": candidate.BASE_FILES_SHA256,
            "historical_payload_verified": False, "policy_sha256": H,
            "permit_issuance_authorized": False, "live_production_authorized": False}
        self.append("POLICY_ACCEPTANCE", policy)
        self.append("SOURCE_QUALIFICATION", {**bound, "scope_class": "ADMINISTRATIVE_ONLY",
            "base_sequence": candidate.BASE_SEQUENCE, "base_head": candidate.BASE_HEAD,
            "base_files_sha256": candidate.BASE_FILES_SHA256, "historical_payload_verified": False,
            "release_sha256": H, "source_map_sha256": H, "validation_report_sha256": H,
            "technical_review_sha256": H, "permit_issuance_authorized": False,
            "live_production_authorized": False})
        self.append("EVIDENCE_GAP_DISPOSITION", {"historical_gap": {
            "path": candidate.GAP_PATH, "expected_sha256": candidate.GAP_EXPECTED_SHA256,
            "current_sha256": candidate.GAP_CURRENT_SHA256, "status": "UNRECOVERED_UNVERIFIED"}})
        self.append("FRESH_LINEAGE_AUTHORIZATION", {"date": "2023-06-27", "lineage_sequence": 3,
            "parent_attempt_ids": [candidate.OLD_ATTEMPT, candidate.CONSUMED_SUCCESSOR_ATTEMPT],
            "attempt_id": uuid.uuid4().hex, "max_attempts": 1, "retry_dates": [],
            "new_namespace_sha256": H})
        return self.append("HISTORICAL_CAMPAIGN_AUTHORIZATION", self.campaign())

    def test_migration_preserves_all_78_physical_event_bytes_and_gap_status(self):
        result = self.migrate()
        self.assertEqual(result["event_count"], 79)
        self.assertEqual(result["base_files_sha256"], candidate.BASE_FILES_SHA256)
        self.assertEqual(result["base_head_sha256"], candidate.BASE_HEAD)
        self.assertFalse(result["historical_payload_verified"])
        self.assertTrue(result["fixture_only"])
        self.assertFalse(result["production_authority_granted"])
        original = {p.name: candidate.sha_file(p) for p in BASE.glob("*.json")
                    if int(p.name.split("_", 1)[0]) <= 78}
        copied = {p.name: candidate.sha_file(p) for p in self.registry.glob("*.json")
                  if int(p.name.split("_", 1)[0]) <= 78}
        self.assertEqual(original, copied)
        self.assertEqual(len(original), 78)

    def test_migration_is_idempotent_and_rejects_altered_old_event(self):
        first = self.migrate()
        second = self.migrate()
        self.assertEqual(first["head_sha256"], second["head_sha256"])
        p = self.registry / "00000001_fixture-change.json"
        p.write_text("{}", encoding="utf-8")
        with self.assertRaisesRegex(candidate.RecoveryGovernanceBlocked, "LEGACY_PREFIX_VERIFICATION_FAILED"):
            candidate.verify_fixture_registry(self.registry, fixture=self.fixture)

    def test_owner_decisions_follow_policy_source_gap_lineage_campaign_order(self):
        result = self.complete_fixture_admin_sequence()
        self.assertEqual(result["event_count"], 84)
        self.assertEqual([e["event_type"] for e in result["events"][78:]], [
            "FIXTURE_REGISTRY_EPOCH_MIGRATION",
            *["FIXTURE_OWNER_DECISION:" + kind for kind in candidate.DECISION_ORDER]])
        self.assertFalse(result["historical_payload_verified"])
        self.assertFalse(result["production_authority_granted"])
        self.assertEqual(result["pending_write_count"], 0)

    def test_decision_replay_is_idempotent_but_conflicting_replay_fails(self):
        self.migrate()
        scope = self.policy_scope()
        first = self.append("POLICY_ACCEPTANCE", scope)
        second = self.append("POLICY_ACCEPTANCE", scope)
        self.assertEqual(first["head_sha256"], second["head_sha256"])
        with self.assertRaisesRegex(candidate.RecoveryGovernanceBlocked, "CONFLICTING_DECISION_REPLAY"):
            self.append("POLICY_ACCEPTANCE", self.policy_scope(policy_sha="b" * 64))

    def test_arbitrary_gate_skip_is_rejected(self):
        self.migrate()
        with self.assertRaisesRegex(candidate.RecoveryGovernanceBlocked, "GATE_ORDER_INVALID"):
            self.append("SOURCE_QUALIFICATION", {"release_sha256": H, "source_map_sha256": H})

    def test_gap_disposition_never_converts_current_bytes_to_historical_verification(self):
        self.migrate()
        bound = self.qualification_scope()
        self.append("POLICY_ACCEPTANCE", self.policy_scope())
        self.append("SOURCE_QUALIFICATION", self.source_scope())
        wrong = {"historical_gap": {"path": candidate.GAP_PATH,
            "expected_sha256": candidate.GAP_EXPECTED_SHA256,
            "current_sha256": candidate.GAP_CURRENT_SHA256, "status": "RECOVERED"}}
        with self.assertRaisesRegex(candidate.RecoveryGovernanceBlocked, "GAP_DISPOSITION_INVALID"):
            self.append("EVIDENCE_GAP_DISPOSITION", wrong)
        self.assertFalse(candidate.verify_fixture_registry(self.registry, fixture=self.fixture)[
            "historical_payload_verified"])

    def test_fresh_lineage_must_reference_both_consumed_failures_and_new_identity(self):
        self.migrate()
        bound = self.qualification_scope()
        self.append("POLICY_ACCEPTANCE", self.policy_scope())
        self.append("SOURCE_QUALIFICATION", self.source_scope())
        self.append("EVIDENCE_GAP_DISPOSITION", {"historical_gap": {
            "path": candidate.GAP_PATH, "expected_sha256": candidate.GAP_EXPECTED_SHA256,
            "current_sha256": candidate.GAP_CURRENT_SHA256, "status": "UNRECOVERED_UNVERIFIED"}})
        bad = {"date": "2023-06-27", "lineage_sequence": 2,
            "parent_attempt_ids": [candidate.OLD_ATTEMPT, candidate.CONSUMED_SUCCESSOR_ATTEMPT],
            "attempt_id": candidate.CONSUMED_SUCCESSOR_ATTEMPT, "new_namespace_sha256": H}
        with self.assertRaisesRegex(candidate.RecoveryGovernanceBlocked, "FRESH_LINEAGE_SCOPE_INVALID"):
            self.append("FRESH_LINEAGE_AUTHORIZATION", bad)

    def test_campaign_advances_across_batches_without_owner_prompts_and_stops_at_failure(self):
        self.complete_fixture_admin_sequence()
        scope = self.campaign()
        success = candidate.simulate_fixture_campaign(scope, fixture=self.fixture)
        self.assertEqual([x["date"] for x in success["states"]], scope["dates"])
        self.assertEqual([x["batch_index"] for x in success["states"]], [0, 0, 1])
        self.assertTrue(all(x["owner_interaction"] is False for x in success["states"]))
        self.assertEqual(success["reconstruction_calls"], 0)
        self.assertEqual(success["publication_calls"], 0)
        self.assertEqual(success["receipt_writes"], 0)
        # A fresh marked root is required for a second immutable simulation.
        other = self.fixture / "other"
        other.mkdir()
        (other / "streamlined_fixture_marker.json").write_bytes(
            candidate.canonical({**candidate.FIXTURE_MARKER, "fixture_id": other.name}) + b"\n")
        stopped = candidate.simulate_fixture_campaign(scope, fixture=other, fail_date="2023-06-29")
        self.assertEqual([x["date"] for x in stopped["states"]], ["2023-06-28", "2023-06-29"])
        self.assertEqual(stopped["unexecuted_dates"], ["2023-06-30"])
        self.assertEqual(stopped["states"][-1]["status"], "FIXTURE_STOPPED_ON_FAILURE")

    def test_campaign_rejects_invalid_scope_and_requires_separate_june27_authority(self):
        bad = self.campaign()
        bad["max_workers"] = 2
        with self.assertRaisesRegex(candidate.RecoveryGovernanceBlocked, "CAMPAIGN_EXECUTION_LIMITS_INVALID"):
            candidate.validate_campaign(bad, fixture_mode=True)
        bad = self.campaign()
        bad["dates"] = ["2023-06-27"]
        bad["max_dates"] = 1
        with self.assertRaisesRegex(candidate.RecoveryGovernanceBlocked, "JUNE27_EXCEPTION_AUTHORITY_REQUIRED"):
            candidate.validate_campaign(bad, fixture_mode=True)

    def test_owner_serializer_rejects_nonowner_without_writing_decision(self):
        answers = iter(["different person"])
        with self.assertRaisesRegex(candidate.RecoveryGovernanceBlocked, "OWNER_IDENTITY_MISMATCH"):
            candidate.create_owner_decision_interactive(
                decision_type="POLICY_ACCEPTANCE", operation="test",
                scope={"scope_class": "ADMINISTRATIVE_ONLY", "historical_payload_verified": False,
                       "base_sequence": 78, "base_head": candidate.BASE_HEAD,
                       "policy_sha256": candidate.sha_file(ROOT / "docs/governance/signalforge_administrative_governance_registry_supplement_v100.md"),
                       "permit_issuance_authorized": False, "live_production_authorized": False},
                evidence={"docs/governance/signalforge_administrative_governance_registry_supplement_v100.md":
                         candidate.sha_file(ROOT / "docs/governance/signalforge_administrative_governance_registry_supplement_v100.md")},
                rationale="test only", input_fn=lambda _prompt: next(answers))
        out = ROOT / "artifacts/current_run/sustain103_streamlined_recovery_v100/owner_decisions"
        self.assertFalse(out.exists())

    def test_owner_approval_and_rejection_require_exact_explicit_phrase(self):
        self.assertEqual(candidate.parse_owner_phrase("APPROVE POLICY_ACCEPTANCE", "POLICY_ACCEPTANCE"),
                         "APPROVE")
        self.assertEqual(candidate.parse_owner_phrase("REJECT POLICY_ACCEPTANCE", "POLICY_ACCEPTANCE"),
                         "REJECT")
        with self.assertRaisesRegex(candidate.RecoveryGovernanceBlocked, "OWNER_DECISION_PHRASE_MISMATCH"):
            candidate.parse_owner_phrase("yes", "POLICY_ACCEPTANCE")

    def test_source_qualification_binds_package_inventory_manifest_and_sources(self):
        from tools.workflow.governance import signalforge_streamlined_successor_registry_v100 as registry
        runtime_sources = {relative: candidate.sha_file(ROOT / relative)
                           for relative in registry.REQUIRED_PRODUCTION_SOURCE_PATHS}
        evidence = dict(runtime_sources)
        evidence.update({"release.zip": "a" * 64, "source_inventory.json": "b" * 64,
                         "release_manifest.json": "c" * 64, "validation_report.json": "d" * 64,
                         "technical_review.md": "e" * 64})
        scope = {"scope_class": "ADMINISTRATIVE_ONLY", "runtime_sources": runtime_sources,
                 "runtime_source_set_sha256": candidate.digest(runtime_sources),
                 "release_sha256": "a" * 64, "source_inventory_sha256": "b" * 64,
                 "release_manifest_sha256": "c" * 64, "validation_report_sha256": "d" * 64,
                 "technical_review_sha256": "e" * 64, "permit_issuance_authorized": False,
                 "live_production_authorized": False}
        candidate._validate_proposed_owner_scope("SOURCE_QUALIFICATION", scope, evidence)

        bad_release = dict(scope, release_sha256="f" * 64)
        with self.assertRaisesRegex(candidate.RecoveryGovernanceBlocked,
                                    "SOURCE_RELEASE_EVIDENCE_BINDING_INVALID"):
            candidate._validate_proposed_owner_scope("SOURCE_QUALIFICATION", bad_release, evidence)
        bad_source_evidence = dict(evidence)
        bad_source_evidence[next(iter(runtime_sources))] = "f" * 64
        with self.assertRaisesRegex(candidate.RecoveryGovernanceBlocked,
                                    "SOURCE_RELEASE_EVIDENCE_BINDING_INVALID"):
            candidate._validate_proposed_owner_scope("SOURCE_QUALIFICATION", scope, bad_source_evidence)

    def test_owner_policy_bootstrap_serializer_is_explicit_and_fixture_only(self):
        policy = ROOT / "docs/governance/signalforge_streamlined_recovery_amendment_candidate_v100.md"
        policy_sha = candidate.sha_file(policy)
        scope = {"scope_class": "ADMINISTRATIVE_ONLY", "historical_payload_verified": False,
                 "base_sequence": candidate.BASE_SEQUENCE, "base_head": candidate.BASE_HEAD,
                 "base_files_sha256": candidate.BASE_FILES_SHA256,
                 "policy_sha256": policy_sha, "permit_issuance_authorized": False,
                 "live_production_authorized": False}
        evidence = {policy.relative_to(ROOT).as_posix(): policy_sha}
        approved = iter(["FIXTURE_OWNER_NOT_HUMAN", "APPROVE POLICY_ACCEPTANCE"])
        path = candidate.create_owner_decision_interactive(
            decision_type="POLICY_ACCEPTANCE", operation="fixture-policy-test", scope=scope,
            evidence=evidence, rationale="Synthetic serializer test only", input_fn=lambda _p: next(approved),
            fixture_root_path=self.fixture)
        record = candidate.verify_fixture_owner_decision(
            path, fixture=self.fixture, decision_type="POLICY_ACCEPTANCE")
        self.assertEqual(record["decision"], "APPROVE")
        self.assertFalse(record["scope"]["production_authority_granted"])
        self.assertFalse(record["scope"]["campaign_authority_granted"])
        self.assertTrue(path.is_relative_to(self.fixture))
        self.migrate()
        appended = candidate.append_fixture_owner_decision(
            self.registry, path, fixture=self.fixture)
        self.assertEqual(appended["event_count"], candidate.BASE_SEQUENCE + 2)
        self.assertEqual(appended["decisions"][0]["decision_type"], "POLICY_ACCEPTANCE")
        self.assertEqual(appended["events"][79]["body"]["owner_decision_ref"]["record_sha256"],
                         record["record_sha256"])
        with self.assertRaisesRegex(candidate.RecoveryGovernanceBlocked,
                                    "PRODUCTION_OWNER_RECORD_PATH_INVALID"):
            candidate.validate_production_owner_decision(path, "POLICY_ACCEPTANCE")

    def test_owner_policy_rejection_is_fixture_only_and_has_no_approval_effect(self):
        policy = ROOT / "docs/governance/signalforge_streamlined_recovery_amendment_candidate_v100.md"
        policy_sha = candidate.sha_file(policy)
        scope = {"scope_class": "ADMINISTRATIVE_ONLY", "historical_payload_verified": False,
                 "base_sequence": candidate.BASE_SEQUENCE, "base_head": candidate.BASE_HEAD,
                 "base_files_sha256": candidate.BASE_FILES_SHA256,
                 "policy_sha256": policy_sha, "permit_issuance_authorized": False,
                 "live_production_authorized": False}
        rejected = iter(["FIXTURE_OWNER_NOT_HUMAN", "REJECT POLICY_ACCEPTANCE"])
        path = candidate.create_owner_decision_interactive(
            decision_type="POLICY_ACCEPTANCE", operation="fixture-policy-test", scope=scope,
            evidence={policy.relative_to(ROOT).as_posix(): policy_sha},
            rationale="Synthetic rejection serializer test", input_fn=lambda _p: next(rejected),
            fixture_root_path=self.fixture)
        record = candidate.verify_fixture_owner_decision(path, fixture=self.fixture)
        self.assertEqual(record["decision"], "REJECT")
        self.assertFalse(record["scope"]["production_authority_granted"])
        self.assertFalse(record["scope"]["campaign_authority_granted"])
        self.migrate()
        rejected = candidate.append_fixture_owner_decision(
            self.registry, path, fixture=self.fixture)
        self.assertTrue(rejected["owner_decision_rejected"])
        self.assertFalse(rejected["registry_advanced"])
        self.assertEqual(candidate.verify_fixture_registry(
            self.registry, fixture=self.fixture)["event_count"], candidate.BASE_SEQUENCE + 1)

    def test_fresh_windows_subprocess_binds_real_candidate_runtime_guard(self):
        from tools.workflow.historical_replay import sustain103_recovery_runtime_candidate_v100 as runtime
        self.migrate()
        runtime_sources = {
            "tools/workflow/governance/sustain103_evidence_reconciliation_candidate_v100.py":
                candidate.sha_file(ROOT / "tools/workflow/governance/sustain103_evidence_reconciliation_candidate_v100.py"),
            "tools/workflow/historical_replay/sustain103_recovery_runtime_candidate_v100.py":
                candidate.sha_file(runtime.__file__),
        }
        bound = {"runtime_sources": runtime_sources,
                 "runtime_source_set_sha256": candidate.digest(runtime_sources)}
        self.append("POLICY_ACCEPTANCE", self.policy_scope() | bound)
        self.append("SOURCE_QUALIFICATION", self.source_scope() | bound)
        code = (
            "import json,sys; from pathlib import Path; "
            "from tools.workflow.governance import signalforge_streamlined_recovery_candidate_v100 as c; "
            "from tools.workflow.historical_replay import sustain103_recovery_runtime_candidate_v100 as r; "
            "x=c.bind_fixture_runtime_context(Path(sys.argv[1]), fixture=Path(sys.argv[2]), runtime_module=r); "
            "print(json.dumps({'event_count':x.verified['event_count'],'forward_source_qualified':"
            "x.verified['forward_source_qualified'],'head_sha256':x.verified['head_sha256'],"
            "'fixture_only':x.verified['fixture_only'],'production_authority_granted':"
            "x.verified['production_authority_granted']}))"
        )
        result = subprocess.run([sys.executable, "-B", "-c", code, str(self.registry), str(self.fixture)],
                                cwd=ROOT, text=True, capture_output=True, check=False)
        self.assertEqual(result.returncode, 0, msg=result.stderr)
        out = json.loads(result.stdout.strip())
        self.assertEqual(out["event_count"], 81)
        self.assertTrue(out["forward_source_qualified"])
        self.assertTrue(out["fixture_only"])
        self.assertFalse(out["production_authority_granted"])

    def test_campaign_simulation_rejects_canonical_storage_root(self):
        with self.assertRaisesRegex(candidate.RecoveryGovernanceBlocked, "FIXTURE_ROOT_OUTSIDE_ISOLATED"):
            candidate.simulate_fixture_campaign(self.campaign(), fixture=ROOT / "workflow/governance")


if __name__ == "__main__":
    unittest.main()
