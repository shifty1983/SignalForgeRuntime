from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import unittest
import uuid

from tools.workflow.governance import signalforge_admin_registry_successor_v102 as v102
from tools.workflow.governance import signalforge_streamlined_recovery_candidate_v100 as base
from tools.workflow.governance import signalforge_streamlined_successor_registry_v100 as registry
from tools.workflow.historical_replay import signalforge_streamlined_runtime_context_v100 as context

ROOT = Path(__file__).resolve().parents[1]
SOURCE_REGISTRY = ROOT / "workflow/governance/decision_registry_v100"
PREPARED = ROOT / "artifacts/srjpf/j27_v111_pf_20261030/batch_manifest_june27_successor_v110.json"
PREFIX = ROOT / "artifacts/srjpf/j27_v111_pf_20261030/accepted_prefix_reference_v110.json"
ENTRY = ROOT / "tools/workflow/historical_replay/sustain103_streamlined_v112_entrypoint_candidate_v100.py"
CONTEXT_MODULE = ROOT / "tools/workflow/historical_replay/signalforge_streamlined_runtime_context_v100.py"


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write_json(path, value):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_bytes(registry.canonical(value) + b"\n")


class StreamlinedRuntimeContextTests(unittest.TestCase):
    def setUp(self):
        registry.TEST_ROOT_PARENT.mkdir(parents=True, exist_ok=True)
        self.root = registry.TEST_ROOT_PARENT / ("ctx_" + uuid.uuid4().hex[:12])
        self.root.mkdir()
        self.addCleanup(self._cleanup)
        self.authority = registry.IsolatedTestTrustRoot(self.root, create=True)
        self.base_registry = self.root / "base_registry"
        self.base_registry.mkdir()
        self.predecessor_event_hashes = {
            event.name: sha(event) for _, _, event in v102._event_files(SOURCE_REGISTRY)}
        self.source_prefix_sha = sha(PREFIX)
        for _, _, event in v102._event_files(SOURCE_REGISTRY):
            shutil.copyfile(event, self.base_registry / event.name)
        self.successor_registry = self.root / "successor_registry"
        sources = {
            "tools/workflow/governance/signalforge_streamlined_successor_registry_v100.py":
                sha(ROOT / "tools/workflow/governance/signalforge_streamlined_successor_registry_v100.py"),
            "tools/workflow/governance/signalforge_streamlined_recovery_candidate_v100.py":
                sha(ROOT / "tools/workflow/governance/signalforge_streamlined_recovery_candidate_v100.py"),
            "tools/workflow/governance/sustain103_evidence_reconciliation_candidate_v100.py":
                sha(ROOT / "tools/workflow/governance/sustain103_evidence_reconciliation_candidate_v100.py"),
            "tools/workflow/historical_replay/signalforge_streamlined_runtime_context_v100.py": sha(CONTEXT_MODULE),
            "tools/workflow/historical_replay/sustain103_streamlined_v112_entrypoint_candidate_v100.py": sha(ENTRY),
        }
        common = {"scope_class": "ADMINISTRATIVE_ONLY", "base_sequence": base.BASE_SEQUENCE,
            "base_head": base.BASE_HEAD, "base_files_sha256": base.BASE_FILES_SHA256,
            "historical_payload_verified": False, "historical_gap": {
                "path": base.GAP_PATH, "expected_sha256": base.GAP_EXPECTED_SHA256,
                "current_sha256": base.GAP_CURRENT_SHA256, "status": "UNRECOVERED_UNVERIFIED"},
            "permit_issuance_authorized": False,
            "live_production_authorized": False, "production_authority_granted": False,
            "runtime_sources": sources,
            "runtime_source_set_sha256": base.digest(sources)}
        self.policy = self.authority.authorize_test_scope("POLICY_ACCEPTANCE", {
            **common, "policy_sha256": "a" * 64})
        self.source_scope = {**common, "release_sha256": "b" * 64, "source_map_sha256": "c" * 64}
        self.source = self.authority.authorize_test_scope("SOURCE_QUALIFICATION", self.source_scope)
        registry.bootstrap_successor_registry(SOURCE_REGISTRY, self.successor_registry,
            policy_path=self.policy, authority=self.authority)
        registry.append_successor_decision(self.successor_registry, "POLICY_ACCEPTANCE", self.policy,
                                           authority=self.authority)
        registry.append_successor_decision(self.successor_registry, "SOURCE_QUALIFICATION",
                                           self.source, authority=self.authority)
        gap = {"historical_payload_verified": False, "historical_gap": {
            "path": base.GAP_PATH, "expected_sha256": base.GAP_EXPECTED_SHA256,
            "current_sha256": base.GAP_CURRENT_SHA256, "status": "UNRECOVERED_UNVERIFIED"}}
        gap_ref = self.authority.authorize_test_scope("EVIDENCE_GAP_DISPOSITION", gap)
        registry.append_successor_decision(self.successor_registry, "EVIDENCE_GAP_DISPOSITION", gap_ref,
                                           authority=self.authority)
        self.attempt = uuid.uuid4().hex
        self.lineage_scope = {"scope_class": "ADMINISTRATIVE_ONLY", "date": "2023-06-27",
            "lineage_sequence": 3,
            "parent_attempt_ids": [base.OLD_ATTEMPT, base.CONSUMED_SUCCESSOR_ATTEMPT],
            "attempt_id": self.attempt, "exception_attempt_id": self.attempt,
            "namespace_sha256": "d" * 64, "max_attempts": 1, "retry_dates": [],
            "production_authority_granted": False, "release_sha256": "b" * 64,
            "source_map_sha256": "c" * 64, "prefix_proof_sha256": "f" * 64}
        self.lineage_ref = self.authority.authorize_test_scope("FRESH_LINEAGE_AUTHORIZATION",
                                                                self.lineage_scope)
        state = registry.append_successor_decision(self.successor_registry,
            "FRESH_LINEAGE_AUTHORIZATION", self.lineage_ref, authority=self.authority)
        self.lineage_event = state["successor_events"][4]
        self.prefix_path = self.root / "accepted_prefix_reference.json"
        shutil.copyfile(PREFIX, self.prefix_path)
        self.manifest_path = self.root / "batches/sustain103-june27-canary/manifest.json"
        self.authorization_path = self.root / "live_authorization.json"
        self.context_path = self.root / "runtime_context.json"
        # The accepted fixture authorization validator requires every
        # fixture-controlled executable path to remain below the isolated
        # trust root. The copy is byte-exact and its physical hash is bound in
        # the plan, then the same copy launches both fresh subprocesses.
        self.controller_path = self.root / "candidate_controller.py"
        shutil.copyfile(ENTRY, self.controller_path)
        self._build_plan_and_campaign()

    def _cleanup(self):
        if self.root.exists() and self.root.resolve().is_relative_to(registry.TEST_ROOT_PARENT.resolve()):
            shutil.rmtree(self.root)

    def _build_plan_and_campaign(self):
        envelope = json.loads(PREPARED.read_text(encoding="utf-8-sig"))
        manifest = envelope["manifest"]
        plan = manifest["plan"]
        permit = plan["permit"]
        permit.update({"controller_path": str(self.controller_path.resolve()),
            "controller_sha256": sha(self.controller_path), "expires_epoch": int(__import__("time").time()) + 7200,
            "exception_attempt_id": self.attempt, "lineage_sequence": 3,
            "exceptional_decision_event_sha256": self.lineage_event["record_sha256"],
            "exceptional_owner_decision_sha256": json.loads(self.lineage_ref.read_bytes())["statement_sha256"],
            "prefix_reference_sha256": json.loads(self.prefix_path.read_bytes())["sha256"],
            "streamlined_context_path": str(self.context_path.resolve()),
            "governance_context": {"authorization_path": str(self.authorization_path.resolve()),
                "registry_root": str(self.base_registry.resolve()),
                "prefix_reference_path": str(self.prefix_path.resolve())}})
        plan["owned_root"] = str((self.root / "state/owned").resolve())
        pins = plan.setdefault("source_pins", {})
        pins["tools/workflow/historical_replay/sustain103_streamlined_v112_entrypoint_candidate_v100.py"] = sha(ENTRY)
        pins["tools/workflow/historical_replay/signalforge_streamlined_runtime_context_v100.py"] = sha(CONTEXT_MODULE)
        pins["tools/workflow/governance/signalforge_streamlined_successor_registry_v100.py"] = sha(
            ROOT / "tools/workflow/governance/signalforge_streamlined_successor_registry_v100.py")
        plan["permit_sha256"] = base.digest(permit)
        manifest["plan_sha256"] = base.digest(plan)
        manifest["phase"] = "PREFLIGHT_READY"
        manifest["lease"] = None
        manifest["active_date"] = None
        manifest["completed"] = {}
        manifest["failure"] = None
        manifest["recovery_executed"] = False
        self.plan_sha = manifest["plan_sha256"]
        prefix_env = json.loads(self.prefix_path.read_bytes())
        auth = {"record_type": "SIGNALFORGE_OWNER_GOVERNANCE_DECISION",
            "decision_id": "TEST-ONLY-STREAMLINED-LIVE-AUTH", "decision_type": "LIVE_PRODUCTION_CONTINUATION",
            "decision": "APPROVE", "decision_timestamp": "TEST_ONLY_NOT_PRODUCTION_AUTHORITY",
            "owner": {"full_identity": "Tony Greener", "stable_owner_identifier": "Tony Greener",
                "role": "System Owner under charter " + __import__(
                    "tools.workflow.historical_replay.sustain103_june27_one_date_successor_v111", fromlist=["CHARTER"]).CHARTER},
            "scope": {"fixture_only": True, "operation": "RUN_SUSTAIN103_JUNE27_EXCEPTIONAL_CANARY",
                "scope_class": "LIVE_PRODUCTION_ONLY", "production_authority_granted": True,
                "dates": ["2023-06-27"], "plan_sha256": self.plan_sha,
                "permit_sha256": base.digest(permit),
                "exceptional_decision_event_sha256": self.lineage_event["record_sha256"],
                "prefix_reference_sha256": prefix_env["sha256"],
                "effective_source_map_sha256": __import__(
                    "tools.workflow.historical_replay.sustain103_june27_one_date_successor_v111",
                    fromlist=["EFFECTIVE_SOURCE_MAP_SHA256"]).EFFECTIVE_SOURCE_MAP_SHA256},
            "record_sha256": None}
        auth["record_sha256"] = base.digest(auth)
        write_json(self.authorization_path, auth)
        write_json(self.manifest_path, {"manifest": manifest, "sha256": base.digest(manifest)})
        campaign_scope = {"scope_class": "BOUNDED_HISTORICAL_CAMPAIGN", "dates": ["2023-06-27"],
            "max_dates": 1, "max_workers": 1, "max_attempts_per_date": 1,
            "automatic_retry": False, "stop_on_first_failure": True,
            "storage_floor_bytes": 70 * 1024**3, "reserve_bytes": 5 * 1024**3,
            "release_sha256": "b" * 64, "source_map_sha256": "c" * 64,
            "plan_sha256": self.plan_sha, "exceptional_attempt_id": self.attempt,
            "exceptional_parent_attempt_ids": self.lineage_scope["parent_attempt_ids"],
            "exceptional_lineage_sequence": 3,
            "exceptional_lineage_authorization_sha256": self.lineage_event["record_sha256"]}
        campaign = self.authority.authorize_test_scope("HISTORICAL_CAMPAIGN_AUTHORIZATION", campaign_scope)
        registry.append_successor_decision(self.successor_registry,
            "HISTORICAL_CAMPAIGN_AUTHORIZATION", campaign, authority=self.authority)
        self.registry_state = registry.verify_successor_registry(self.successor_registry,
                                                                  authority=self.authority)
        context.write_test_context(self.context_path, successor_registry_root=self.successor_registry,
            base_registry_root=self.base_registry, manifest_path=self.manifest_path,
            prefix_reference_path=self.prefix_path, authorization_path=self.authorization_path,
            release_sha256="b" * 64,
            runtime_source_set_sha256=base.digest(self.source_scope["runtime_sources"]),
            state_root=self.root / "state", authority=self.authority)

    def _run(self, argv):
        env = os.environ.copy()
        env["SIGNALFORGE_REPO_ROOT"] = str(ROOT)
        env["PYTHONPATH"] = os.pathsep.join((str(ROOT), str(ROOT / "src")))
        env["PYTHONNOUSERSITE"] = "1"
        return subprocess.run([sys.executable, "-B", str(self.controller_path), *argv],
            cwd=ROOT, env=env, text=True, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, timeout=180)

    def test_fresh_controller_and_worker_processes_revalidate_successor_context(self):
        manifest = json.loads(self.manifest_path.read_bytes())["manifest"]
        args = ["execute", "--repo", str(ROOT), "--batch", str(self.manifest_path),
            "--plan-sha256", self.plan_sha, "--authorization", str(self.authorization_path),
            "--registry", str(self.base_registry), "--prefix-reference", str(self.prefix_path),
            "--max-dates", "1", "--batch-id", "sustain103-june27-canary", "--live-authorized"]
        execution = self._run(args)
        # The reconstruction test boundary deliberately fails closed after
        # worker registration; the wrapper must propagate that nested failure.
        self.assertEqual(execution.returncode, 1, execution.stdout)
        self.assertTrue((self.root / "reconstruction_boundary.json").is_file(), execution.stdout)
        boundary = json.loads((self.root / "reconstruction_boundary.json").read_bytes())
        self.assertFalse(boundary["historical_reconstruction_executed"])
        self.assertEqual(manifest["plan"]["dates"], ["2023-06-27"])
        state_path = self.root / "state" / "admission_state_v100.json"
        state_envelope = json.loads(state_path.read_bytes())
        state = state_envelope["state"]
        self.assertTrue(state.get("fixture_mode"))
        self.assertEqual(len(state["leases"]), 1)
        lease = next(iter(state["leases"].values()))
        self.assertEqual(lease["status"], "FAILED_BLOCKED")
        self.assertEqual(lease["active_date"], None)
        self.assertEqual(lease["permit"]["dates"], ["2023-06-27"])
        self.assertEqual(lease["dates"]["2023-06-27"]["attempts"], 1)
        self.assertEqual(len(lease["workers"]), 1)
        self.assertNotEqual(lease["owner"]["pid"], lease["workers"][0]["pid"])
        self.assertEqual(lease["accounting"], {})
        self.assertIsNone(lease["publication"])
        self.assertEqual(self.registry_state["event_count"], 84)
        self.assertFalse(self.registry_state["historical_payload_verified"])
        self.assertEqual({event.name: sha(event) for _, _, event in v102._event_files(SOURCE_REGISTRY)},
                         self.predecessor_event_hashes)
        self.assertEqual(sha(PREFIX), self.source_prefix_sha)
        bad = json.loads(self.manifest_path.read_bytes())
        bad["manifest"]["plan"]["dates"] = ["2023-06-28"]
        write_json(self.manifest_path, {"manifest": bad["manifest"],
                                        "sha256": base.digest(bad["manifest"])})
        rejected = self._run(["worker", "--repo", str(ROOT), "--batch", str(self.manifest_path),
            "--state", str(self.root / "state"), "--lease", "a" * 32, "--date", "2023-06-27"])
        self.assertNotEqual(rejected.returncode, 0)
        self.assertIn("RUNTIME_CONTEXT_PLAN_OR_LINEAGE_MISMATCH", rejected.stdout)


if __name__ == "__main__":
    unittest.main()
