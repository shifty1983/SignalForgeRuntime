"""Isolated tests for the prospective administrative governance registry."""
from __future__ import annotations

import hashlib
import json
import sys
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.workflow.governance import signalforge_admin_decision_registry_v100 as registry


REPO = registry.repository_root()
CHARTER = REPO / "docs/recovery/signalforge_single_owner_governance_charter_v100.md"
ADOPTION = REPO / (
    "artifacts/current_run/signalforge_single_owner_governance_charter_v100/"
    "charter_adoption_decision_v101.json"
)
OWNER_ACCEPTANCE = REPO / (
    "artifacts/current_run/signalforge_admin_governance_registry_v100/"
    "owner_acceptance_decision_v100.json"
)
VALIDATION_REPORT = REPO / (
    "artifacts/current_run/signalforge_admin_governance_registry_v100/validation_report.json"
)
PROTECTED = [
    REPO / "workflow/current/workflow_ledger.md",
    REPO / "workflow/current/workflow_contract.json",
    REPO / "workflow/current/signalforge_current_workflow.json",
    REPO / "workflow/current/signalforge_current_stage_status.json",
    REPO / "workflow/current/signalforge_current_provenance_manifest.json",
    REPO / "workflow/current/CURRENT_WORKFLOW.lock.json",
]


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def seal(record: dict) -> dict:
    record["record_sha256"] = None
    record["record_sha256"] = sha(canonical(record))
    return record


class RegistryFixture(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = REPO / "artifacts" / "current_run" / "signalforge_admin_governance_registry_v100"
        self.temp.mkdir(parents=True, exist_ok=True)
        self.registry_root = self.temp
        self.fixture_files: list[Path] = []
        for path in list(self.registry_root.glob("[0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]_*.json")):
            path.unlink()
        for path in list(self.registry_root.glob(".pending-*.json")):
            path.unlink()
        (self.registry_root / ".writer.lock").unlink(missing_ok=True)
        self.evidence_path = self.temp / "validation.fixture"
        self.fixture_files.append(self.evidence_path)
        self.evidence_path.write_text('{"result":"PASS"}\n', encoding="utf-8")
        self.authority = registry.load_adopted_authority(REPO)
        self.implementation_auth = self.write_auth(
            "ADMIN_GOVERNANCE_IMPLEMENTATION_AUTHORIZATION", "2026-10-23T20:00:00Z"
        )
        self.acceptance_auth = self.write_actual_format_acceptance_fixture()

    def tearDown(self) -> None:
        for path in list(self.registry_root.glob("[0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]_*.json")):
            path.unlink(missing_ok=True)
        for path in list(self.registry_root.glob(".pending-*.json")):
            path.unlink(missing_ok=True)
        (self.registry_root / ".writer.lock").unlink(missing_ok=True)
        for path in self.fixture_files:
            path.unlink(missing_ok=True)

    def write_auth(self, decision_type: str, timestamp: str, *, owner: str | None = None, operation: str = "ADMIN_REGISTRY_SUPPLEMENT_V100") -> Path:
        evidence = [
            {"path": self.authority["charter_path"], "sha256": self.authority["charter_sha256"]},
            {"path": self.authority["adoption_path"], "sha256": self.authority["adoption_file_sha256"]},
        ]
        record = seal({
            "record_type": "SIGNALFORGE_OWNER_GOVERNANCE_DECISION",
            "record_version": "v100",
            "decision_id": uuid.uuid4().hex,
            "decision_type": decision_type,
            "decision": "APPROVE",
            "owner": {
                "full_identity": owner or self.authority["owner_identity"],
                "stable_owner_identifier": self.authority["stable_owner_identifier"],
                "authority": "SYSTEM_OWNER under adopted charter",
            },
            "decided_at_utc": timestamp,
            "scope": {
                "operation": operation,
                "scope_class": "ADMINISTRATIVE_ONLY",
                "production_authority_granted": False,
                "evidence": evidence,
                "source_sha256": self.current_source_hashes(),
                "limits_and_exclusions": [
                    "No workflow/current mutation",
                    "No permit, retry, recovery, or production authority",
                ],
            },
            "rationale": "Isolated test fixture authorization only.",
            "supersedes_decision_id": None,
        })
        path = self.temp / f"owner-{decision_type.lower()}-{uuid.uuid4().hex}.fixture"
        path.write_bytes(canonical(record) + b"\n")
        self.fixture_files.append(path)
        return path

    def current_source_hashes(self) -> dict[str, str]:
        paths = [
            "docs/governance/signalforge_administrative_governance_registry_supplement_v100.md",
            "tools/workflow/governance/signalforge_admin_decision_registry_v100.py",
            "tests/test_signalforge_admin_decision_registry_v100.py",
            "artifacts/current_run/signalforge_admin_governance_registry_v100/validation_report.json",
        ]
        return {path: sha((REPO / path).read_bytes()) for path in paths}

    def write_actual_format_acceptance_fixture(self) -> Path:
        # Use the real immutable decision's schema without editing that record.
        record = json.loads(OWNER_ACCEPTANCE.read_text(encoding="utf-8"))
        record["decision_id"] = f"FIXTURE-{uuid.uuid4().hex}"
        record["decided_at_utc"] = "2026-10-23T20:01:00Z"
        current = self.current_source_hashes()
        record["scope"]["source_sha256"] = current
        for item in record["scope"]["evidence"]:
            if item["path"] in current:
                item["sha256"] = current[item["path"]]
        seal(record)
        path = self.temp / f"owner-policy-acceptance-{uuid.uuid4().hex}.fixture"
        path.write_bytes(canonical(record) + b"\n")
        self.fixture_files.append(path)
        return path

    def event(self, kind: str, minute: int, *, event_id: str | None = None, **kwargs) -> dict:
        accepting = kind in {"OWNER_DECISION", "MARK_ACCEPTED", "ADVANCE"}
        base = {
            "event_id": event_id or uuid.uuid4().hex,
            "event_type": kind,
            "gate_id": "ADMIN_REGISTRY_SUPPLEMENT_V100",
            "decision_type": "POLICY_ACCEPTANCE" if accepting else "ADMIN_GOVERNANCE_AMENDMENT",
            "decision": "APPROVE",
            "operation": (
                "ACCEPT_SIGNALFORGE_ADMINISTRATIVE_GOVERNANCE_REGISTRY_SUPPLEMENT_V100"
                if accepting else "ADMIN_REGISTRY_SUPPLEMENT_V100"
            ),
            "occurred_at_utc": f"2026-10-23T20:{minute:02d}:00Z",
            "evidence": [{"path": str(self.evidence_path), "sha256": sha(self.evidence_path.read_bytes())}],
        }
        base.update(kwargs)
        return base

    def append(self, event: dict, authorization: Path | None = None) -> dict:
        auth = authorization or (
            self.acceptance_auth if event["event_type"] in {"OWNER_DECISION", "MARK_ACCEPTED", "ADVANCE"}
            else self.implementation_auth
        )
        return registry.append_event(
            self.registry_root,
            event,
            auth,
            authority=self.authority,
            repo=REPO,
            fixture_mode=True,
        )

    def complete_supplement_gate(self) -> list[dict]:
        events = [
            self.event("GATE_OPENED", 2, decision_type="ADMIN_GOVERNANCE_AMENDMENT"),
            self.event("GATE_CLOSED", 3, decision_type="ADMIN_GOVERNANCE_AMENDMENT"),
            self.event("GATE_DOCUMENTED", 4, decision_type="ADMIN_GOVERNANCE_AMENDMENT"),
            self.event("OWNER_DECISION", 5, decision_type="POLICY_ACCEPTANCE"),
            self.event("MARK_ACCEPTED", 6),
            self.event("ADVANCE", 7, next_admin_gate="ADMIN_CHARTER_ADOPTION_RECOGNITION_V100"),
        ]
        return [self.append(event) for event in events]


class TestAuthorityAndScope(RegistryFixture):
    def test_adopted_charter_and_record_are_verified_without_mutation(self):
        before = [sha(path.read_bytes()) for path in PROTECTED]
        authority = registry.load_adopted_authority(REPO)
        after = [sha(path.read_bytes()) for path in PROTECTED]
        self.assertEqual(authority["owner_identity"], "Tony Greener")
        self.assertEqual(authority["charter_sha256"], "c9c061e368e6fbe6141db0cfbfeacff272a57a6cd1ebab4568e1fcb426c9042f")
        self.assertEqual(authority["adoption_decided_at_utc"], "2026-10-23T19:23:26Z")
        self.assertEqual(before, after)

    def test_wrong_owner_authorization_is_rejected(self):
        event = self.event("GATE_OPENED", 2, decision_type="ADMIN_GOVERNANCE_AMENDMENT")
        wrong = self.write_auth("ADMIN_GOVERNANCE_IMPLEMENTATION_AUTHORIZATION", "2026-10-23T20:00:00Z", owner="Other Person")
        with self.assertRaisesRegex(registry.RegistryError, "OWNER_IDENTITY_MISMATCH"):
            self.append(event, wrong)
        self.assertEqual(list(self.registry_root.glob("[0-9]*.json")), [])

    def test_actual_immutable_policy_acceptance_record_is_stale_for_corrected_sources(self):
        original = OWNER_ACCEPTANCE.read_bytes()
        record = json.loads(original)
        self.assertEqual(record["decision"], "APPROVE")
        self.assertEqual(record["decision_type"], "POLICY_ACCEPTANCE")
        self.assertEqual(record["owner"]["full_identity"], self.authority["owner_identity"])
        self.assertEqual(record["record_sha256"], registry._record_digest(record, "record_sha256"))
        with self.assertRaisesRegex(registry.RegistryError, "OWNER_AUTHORIZATION_SOURCE_HASH_MISMATCH"):
            registry._validate_authorization(
                OWNER_ACCEPTANCE, self.authority, repo=REPO, fixture_mode=False
            )
        self.assertEqual(OWNER_ACCEPTANCE.read_bytes(), original)

    def test_legacy_noncontract_bootstrap_type_is_rejected(self):
        wrong = self.write_auth(
            "ADMIN_GOVERNANCE_SUPPLEMENT_ACCEPTANCE",
            "2026-10-23T20:01:00Z",
            operation="ACCEPT_SIGNALFORGE_ADMINISTRATIVE_GOVERNANCE_REGISTRY_SUPPLEMENT_V100",
        )
        with self.assertRaisesRegex(registry.RegistryError, "OWNER_AUTHORIZATION_TYPE_FORBIDDEN"):
            self.append(self.event("OWNER_DECISION", 5), wrong)

    def test_incorrect_source_hash_is_rejected(self):
        auth = self.acceptance_auth
        record = json.loads(auth.read_text(encoding="utf-8"))
        record["scope"]["source_sha256"]["tools/workflow/governance/signalforge_admin_decision_registry_v100.py"] = "0" * 64
        seal(record)
        auth.write_bytes(canonical(record) + b"\n")
        with self.assertRaisesRegex(registry.RegistryError, "OWNER_AUTHORIZATION_SOURCE_HASH_MISMATCH"):
            self.append(self.event("OWNER_DECISION", 5), auth)

    def test_corrupted_owner_evidence_hash_is_rejected(self):
        auth = self.acceptance_auth
        record = json.loads(auth.read_text(encoding="utf-8"))
        charter_binding = next(
            item for item in record["scope"]["evidence"]
            if item["path"] == self.authority["charter_path"]
        )
        charter_binding["sha256"] = "f" * 64
        seal(record)
        auth.write_bytes(canonical(record) + b"\n")
        with self.assertRaisesRegex(
            registry.RegistryError,
            "OWNER_AUTHORIZATION_(MISSING_ADOPTION_BINDING|EVIDENCE_HASH_MISMATCH)",
        ):
            self.append(self.event("OWNER_DECISION", 5), auth)

    def test_malformed_owner_authorization_is_rejected(self):
        bad = self.temp / f"malformed-{uuid.uuid4().hex}.fixture"
        bad.write_bytes(b'{"record_type":')
        self.fixture_files.append(bad)
        with self.assertRaisesRegex(registry.RegistryError, "OWNER_AUTHORIZATION_RECORD_MALFORMED"):
            self.append(self.event("GATE_OPENED", 2), bad)
        bad.write_bytes(b"[]\n")
        with self.assertRaisesRegex(registry.RegistryError, "OWNER_AUTHORIZATION_RECORD_MALFORMED"):
            self.append(self.event("GATE_OPENED", 2), bad)

    def test_policy_acceptance_is_restricted_to_the_approved_bootstrap_scope(self):
        bad_gate = self.event("OWNER_DECISION", 5, gate_id="ADMIN_UNRELATED_GATE_V100")
        with self.assertRaisesRegex(registry.RegistryError, "POLICY_ACCEPTANCE_BOOTSTRAP_SCOPE_INVALID"):
            self.append(bad_gate)
        bad_operation = self.event("OWNER_DECISION", 5, operation="ADMIN_REGISTRY_SUPPLEMENT_V100")
        with self.assertRaisesRegex(registry.RegistryError, "POLICY_ACCEPTANCE_BOOTSTRAP_SCOPE_INVALID"):
            self.append(bad_operation)

    def test_missing_authorization_is_rejected(self):
        event = self.event("GATE_OPENED", 2, decision_type="ADMIN_GOVERNANCE_AMENDMENT")
        with self.assertRaises(FileNotFoundError):
            registry.append_event(self.registry_root, event, self.temp / "missing.fixture", authority=self.authority, repo=REPO, fixture_mode=True)

    def test_live_and_trading_stage_scopes_are_rejected(self):
        event = self.event("GATE_OPENED", 2, decision_type="ADMIN_GOVERNANCE_AMENDMENT", gate_id="STAGE15")
        with self.assertRaisesRegex(registry.RegistryError, "NON_ADMIN_GATE_FORBIDDEN"):
            self.append(event)
        event = self.event("GATE_OPENED", 2, decision_type="ADMIN_GOVERNANCE_AMENDMENT", gate_id="ADMIN_REGISTRY_SUPPLEMENT_V100", scope_class="TRADING")
        # scope_class is forcibly set to ADMINISTRATIVE_ONLY by the registry; forbidden authority is checked in the decision.
        auth = self.write_auth("ADMIN_GOVERNANCE_IMPLEMENTATION_AUTHORIZATION", "2026-10-23T20:00:00Z")
        data = json.loads(auth.read_text(encoding="utf-8"))
        data["scope"]["production_authority_granted"] = True
        data["record_sha256"] = None
        data["record_sha256"] = sha(canonical(data))
        auth.write_bytes(canonical(data) + b"\n")
        with self.assertRaisesRegex(registry.RegistryError, "OWNER_DECISION_SCOPE_INVALID"):
            self.append(event, auth)

    def test_production_target_is_pinned_and_workflow_current_is_forbidden(self):
        with self.assertRaisesRegex(registry.RegistryError, "TRADING_WORKFLOW_PATH_FORBIDDEN"):
            registry.verify_registry(REPO / "workflow/current", self.authority, repo=REPO)
        with self.assertRaisesRegex(registry.RegistryError, "PRODUCTION_REGISTRY_ROOT_MISMATCH"):
            registry.verify_registry(REPO / "workflow/governance/other", self.authority, repo=REPO)

    def test_forbidden_decision_type_is_rejected(self):
        event = self.event("GATE_OPENED", 2, decision_type="PERMIT_ISSUANCE")
        with self.assertRaisesRegex(registry.RegistryError, "DECISION_TYPE_FORBIDDEN"):
            self.append(event)

    def test_unrecognized_json_record_is_rejected_even_in_fixture_mode(self):
        unexpected = self.registry_root / "unexpected.json"
        unexpected.write_text("{}\n", encoding="utf-8")
        self.fixture_files.append(unexpected)
        with self.assertRaisesRegex(registry.RegistryError, "UNRECOGNIZED_REGISTRY_RECORD"):
            registry.verify_registry(self.registry_root, self.authority, repo=REPO, fixture_mode=True)


class TestAppendOnlyLifecycle(RegistryFixture):
    def test_close_document_accept_advance_and_chain_verify(self):
        self.complete_supplement_gate()
        result = registry.verify_registry(self.registry_root, self.authority, repo=REPO, fixture_mode=True)
        self.assertEqual(result["event_count"], 6)
        self.assertEqual(result["pending_write_count"], 0)
        self.assertEqual(result["events"][-1]["next_admin_gate"], "ADMIN_CHARTER_ADOPTION_RECOGNITION_V100")

    def test_exact_duplicate_is_idempotent_but_changed_duplicate_is_rejected(self):
        first = self.event("GATE_OPENED", 2, decision_type="ADMIN_GOVERNANCE_AMENDMENT")
        self.append(first)
        result = self.append(first)
        self.assertEqual(result["status"], "ALREADY_APPENDED")
        changed = dict(first, note="changed payload")
        with self.assertRaisesRegex(registry.RegistryError, "EVENT_ID_CONFLICT"):
            self.append(changed)

    def test_duplicate_genesis_is_idempotent_but_second_genesis_is_forbidden(self):
        event = self.event("GATE_OPENED", 2, decision_type="ADMIN_GOVERNANCE_AMENDMENT")
        self.assertEqual(self.append(event)["status"], "APPENDED")
        self.assertEqual(self.append(event)["status"], "ALREADY_APPENDED")
        with self.assertRaisesRegex(registry.RegistryError, "ADMIN_GATE_NOT_AUTHORIZED_BY_PREVIOUS_ADVANCE"):
            self.append(self.event("GATE_OPENED", 3, decision_type="ADMIN_GOVERNANCE_AMENDMENT"))

    def test_concurrent_exact_append_has_one_durable_event(self):
        event = self.event("GATE_OPENED", 2, decision_type="ADMIN_GOVERNANCE_AMENDMENT")
        def run():
            return self.append(event)["status"]
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = sorted(pool.map(lambda _: run(), range(2)))
        self.assertEqual(results, ["ALREADY_APPENDED", "APPENDED"])
        self.assertEqual(registry.verify_registry(self.registry_root, self.authority, repo=REPO, fixture_mode=True)["event_count"], 1)

    def test_interrupted_atomic_publish_can_be_recovered_exactly(self):
        event = self.event("GATE_OPENED", 2, decision_type="ADMIN_GOVERNANCE_AMENDMENT")
        with mock.patch.object(registry, "_move_file_write_through", side_effect=OSError("injected after durable temp write")):
            with self.assertRaisesRegex(OSError, "injected"):
                self.append(event)
        state = registry.verify_registry(self.registry_root, self.authority, repo=REPO, fixture_mode=True)
        self.assertEqual(state["event_count"], 0)
        self.assertEqual(state["pending_write_count"], 1)
        recovered = registry.recover_complete_pending(
            self.registry_root,
            event["event_id"],
            authority=self.authority,
            repo=REPO,
            fixture_mode=True,
        )
        self.assertEqual(recovered["status"], "RECOVERED")
        self.assertEqual(registry.verify_registry(self.registry_root, self.authority, repo=REPO, fixture_mode=True)["event_count"], 1)

    def test_incomplete_pending_write_fails_closed_and_is_preserved(self):
        pending = self.registry_root / f".pending-{uuid.uuid4().hex}-{uuid.uuid4().hex}.json"
        self.registry_root.mkdir(parents=True, exist_ok=True)
        pending.write_bytes(b'{"record_type":')
        event = self.event("GATE_OPENED", 2, decision_type="ADMIN_GOVERNANCE_AMENDMENT")
        with self.assertRaisesRegex(registry.RegistryError, "PENDING_APPEND_REQUIRES_EXACT_RECOVERY"):
            self.append(event)
        self.assertTrue(pending.exists())
        with self.assertRaisesRegex(registry.RegistryError, "PENDING_EVENT_NOT_UNIQUE"):
            registry.recover_complete_pending(self.registry_root, event["event_id"], authority=self.authority, repo=REPO, fixture_mode=True)

    def test_corrupt_record_and_linked_evidence_are_rejected(self):
        self.append(self.event("GATE_OPENED", 2, decision_type="ADMIN_GOVERNANCE_AMENDMENT"))
        event_file = next(self.registry_root.glob("[0-9]*.json"))
        event_file.write_bytes(event_file.read_bytes().replace(b"GATE_OPENED", b"GATE_CLOSED"))
        with self.assertRaises(registry.RegistryError):
            registry.verify_registry(self.registry_root, self.authority, repo=REPO, fixture_mode=True)

    def test_linked_evidence_mutation_is_rejected(self):
        self.append(self.event("GATE_OPENED", 2, decision_type="ADMIN_GOVERNANCE_AMENDMENT"))
        self.evidence_path.write_text("altered\n", encoding="utf-8")
        with self.assertRaisesRegex(registry.RegistryError, "LINKED_EVIDENCE_HASH_MISMATCH"):
            registry.verify_registry(self.registry_root, self.authority, repo=REPO, fixture_mode=True)

    def test_registry_reader_rechecks_authorization_class(self):
        self.append(self.event("GATE_OPENED", 2, decision_type="ADMIN_GOVERNANCE_AMENDMENT"))
        event_file = next(self.registry_root.glob("[0-9]*.json"))
        record = json.loads(event_file.read_text(encoding="utf-8"))
        acceptance = registry._validate_authorization(
            self.write_auth("SOURCE_QUALIFICATION", "2026-10-23T20:05:00Z"),
            self.authority, repo=REPO, fixture_mode=True
        )[1]
        record["authorization"] = acceptance
        record["record_sha256"] = None
        record["record_sha256"] = sha(canonical(record))
        event_file.write_bytes(canonical(record) + b"\n")
        with self.assertRaisesRegex(registry.RegistryError, "IMPLEMENTATION_AUTHORIZATION_REQUIRED"):
            registry.verify_registry(self.registry_root, self.authority, repo=REPO, fixture_mode=True)

    def test_admin_advance_cannot_target_stage15(self):
        self.append(self.event("GATE_OPENED", 2, decision_type="ADMIN_GOVERNANCE_AMENDMENT"))
        self.append(self.event("GATE_CLOSED", 3, decision_type="ADMIN_GOVERNANCE_AMENDMENT"))
        self.append(self.event("GATE_DOCUMENTED", 4, decision_type="ADMIN_GOVERNANCE_AMENDMENT"))
        self.append(self.event("OWNER_DECISION", 5, decision_type="POLICY_ACCEPTANCE"))
        self.append(self.event("MARK_ACCEPTED", 6))
        bad = self.event("ADVANCE", 7, next_admin_gate="STAGE15")
        with self.assertRaisesRegex(registry.RegistryError, "TRADING_STAGE_ADVANCE_FORBIDDEN"):
            self.append(bad)

    def test_recognition_preserves_original_adoption_time_and_is_not_retroactive(self):
        self.append(self.event("GATE_OPENED", 2, decision_type="ADMIN_GOVERNANCE_AMENDMENT"))
        self.append(self.event("GATE_CLOSED", 3, decision_type="ADMIN_GOVERNANCE_AMENDMENT"))
        self.append(self.event("GATE_DOCUMENTED", 4, decision_type="ADMIN_GOVERNANCE_AMENDMENT"))
        event = self.event(
            "OWNER_DECISION",
            5,
            gate_id="ADMIN_REGISTRY_SUPPLEMENT_V100",
            operation="ADMIN_REGISTRY_SUPPLEMENT_V100",
            decision_type="CHARTER_ADOPTION_RECOGNITION",
            adoption_decision_id=self.authority["adoption_decision_id"],
            adoption_decided_at_utc=self.authority["adoption_decided_at_utc"],
        )
        auth = self.write_auth(
            "CHARTER_ADOPTION_RECOGNITION",
            "2026-10-23T20:05:00Z",
            operation="ADMIN_REGISTRY_SUPPLEMENT_V100",
        )
        result = self.append(event, auth)
        self.assertEqual(result["record"]["adoption_decided_at_utc"], "2026-10-23T19:23:26Z")
        self.assertNotEqual(result["record"]["adoption_decided_at_utc"], result["record"]["occurred_at_utc"])


class TestProtectedWorkflowUnchanged(RegistryFixture):
    def test_fixture_events_do_not_change_workflow_sources_or_create_live_registry(self):
        before = {str(path): sha(path.read_bytes()) for path in PROTECTED}
        self.complete_supplement_gate()
        after = {str(path): sha(path.read_bytes()) for path in PROTECTED}
        self.assertEqual(before, after)
        live_root = REPO / "workflow/governance/decision_registry_v100"
        self.assertFalse(live_root.exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
