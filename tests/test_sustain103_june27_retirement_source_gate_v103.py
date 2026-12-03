"""Windows fixture tests for the single-purpose June 27 source subgate."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import uuid
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
import sys
sys.path[:0] = [str(ROOT), str(ROOT / "src")]
sys.dont_write_bytecode = True

from tools.workflow.governance import signalforge_admin_registry_successor_v102 as v102
from tools.workflow.governance import signalforge_admin_registry_successor_v103 as v103
from tools.workflow.historical_replay import sustain103_qualified_source_transition_resolver_v102 as resolver
from tools.workflow.historical_replay import sustain103_june27_one_date_successor_v105 as successor
from tools.workflow.historical_replay import capacity_capped_production_recovery_batch_v100 as batch
from signalforge.runtime.storage_governance_v100 import GIB
from signalforge.runtime.storage_governance_failed_lease_disposition_v100 import DispositionVolumeGovernance


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


class RetirementSourceGateTests(unittest.TestCase):
    def setUp(self):
        base = ROOT / "artifacts/srjpf"
        base.mkdir(parents=True, exist_ok=True)
        self.work = base / ("j27-source-gate-" + uuid.uuid4().hex[:12])
        self.work.mkdir()
        # Keep non-event decision evidence outside the registry directory;
        # the accepted event inventory rejects every unrecognized file.
        self.registry = self.work / "registry"
        self.registry.mkdir()
        canonical_registry = ROOT / "workflow/governance/decision_registry_v100"
        self.base_files = {}
        for _, _, source in v102._event_files(canonical_registry)[:v103.BASE_SEQUENCE]:
            shutil.copyfile(source, self.registry / source.name)
            self.base_files[source.name] = source.read_bytes()
        self.decision_path = self.work / "owner_source_decision.json"
        self.decision = self._decision()
        self._write_decision(self.decision)

    def tearDown(self):
        # Only this uniquely created test fixture is removed.
        shutil.rmtree(self.work, ignore_errors=True)

    def _decision(self, **scope_updates):
        evidence = {
            v103.CONTROLLER: v103.sha(ROOT / v103.CONTROLLER),
            "tests/test_retirement_aware_june27_preflight_v100.py": v103.sha(
                ROOT / "tests/test_retirement_aware_june27_preflight_v100.py"),
            "tests/test_sustain103_june27_retirement_source_gate_v103.py": v103.sha(
                Path(__file__)),
        }
        scope = {
            "operation": v103.OPERATION,
            "gate_id": v103.GATE,
            "parent_gate_id": v103.PARENT_GATE,
            "next_admin_gate": v103.NEXT_GATE,
            "scope_class": "ADMINISTRATIVE_ONLY",
            "registry_sequence": v103.BASE_SEQUENCE,
            "registry_head_sha256": v103.BASE_HEAD,
            "batch_id": v103.BATCH_ID,
            "dates": [v103.DATE],
            "max_dates": 1,
            "effective_source_map_sha256": v103.BASE_EFFECTIVE_SOURCE_MAP_SHA256,
            "production_authority_granted": False,
            "live_production_authorized": False,
            "permit_issuance_authorized": False,
            "lease_activation_authorized": False,
            "evidence_sha256": evidence,
            "source_transition": {
                "path": v103.CONTROLLER,
                "previous_sha256": v103.OLD_CONTROLLER_SHA256,
                "successor_sha256": evidence[v103.CONTROLLER],
            },
        }
        scope.update(scope_updates)
        owner = {
            "authority": "Sole System Owner under adopted charter and explicit scoped authorization",
            "full_identity": v103.OWNER,
            "stable_owner_identifier": v103.OWNER,
            "role": f"SYSTEM_OWNER / PRODUCTION_QUALIFICATION_OWNER under adopted charter SHA-256 {v103.CHARTER}",
        }
        record = {
            "record_type": "SIGNALFORGE_OWNER_GOVERNANCE_DECISION",
            "decision_id": "SG-OWNER-SOURCE-FIXTURE-" + self.work.name,
            "decision_type": v103.DECISION_TYPE,
            "decision": "APPROVE",
            "decided_at_utc": "2026-10-28T00:00:00Z",
            "owner": owner,
            "scope": scope,
            "record_sha256": None,
        }
        record["record_sha256"] = digest(record)
        return record

    def _write_decision(self, record):
        self.decision_path.write_bytes(canonical(record) + b"\n")

    def test_fixture_owner_decision_appends_exact_six_event_subgate_idempotently(self):
        result = v103.append_source_qualification(self.registry, self.decision_path, repo=ROOT)
        self.assertEqual((result["event_count"], result["active_gate"]),
                         (48, v103.PARENT_GATE))
        checked = v103.verify_registry(self.registry, repo=ROOT)
        self.assertTrue(checked["source_transition_accepted"])
        self.assertEqual(checked["event_count"], 48)
        self.assertEqual(checked["events"][41]["record_sha256"], v103.BASE_HEAD)
        self.assertEqual({name: (self.registry / name).read_bytes()
                          for name in self.base_files}, self.base_files)
        again = v103.append_source_qualification(self.registry, self.decision_path, repo=ROOT)
        self.assertEqual(again["status"], "ALREADY_APPENDED")
        self.assertEqual(v103.verify_registry(self.registry, repo=ROOT)["event_count"], 48)

    def test_interrupted_pending_event_recovers_without_duplicate_sequence(self):
        def interrupt(stage):
            if stage == "after_pending_fsync_43":
                raise RuntimeError("fixture interruption")
        with self.assertRaisesRegex(RuntimeError, "fixture interruption"):
            v103.append_source_qualification(self.registry, self.decision_path,
                                             repo=ROOT, inject=interrupt)
        self.assertEqual(len(list(self.registry.glob(".pending-*.json"))), 1)
        recovered = v103.append_source_qualification(self.registry, self.decision_path, repo=ROOT)
        self.assertEqual(recovered["event_count"], 48)
        self.assertFalse(list(self.registry.glob(".pending-*.json")))

    def test_wrong_owner_scope_source_pin_and_stale_head_reject(self):
        cases = (
            {"batch_id": "unrelated"},
            {"dates": ["2023-06-28"]},
            {"registry_head_sha256": "0" * 64},
            {"effective_source_map_sha256": "1" * 64},
            {"source_transition": {"path": v103.CONTROLLER,
                "previous_sha256": "0" * 64,
                "successor_sha256": v103.sha(ROOT / v103.CONTROLLER)}},
        )
        for updates in cases:
            with self.subTest(updates=updates):
                bad = self._decision(**updates)
                self._write_decision(bad)
                with self.assertRaises(v103.RegistryV103Blocked):
                    v103.append_source_qualification(self.registry, self.decision_path, repo=ROOT)
                self._write_decision(self.decision)
        bad_owner = dict(self.decision)
        bad_owner["owner"] = dict(bad_owner["owner"], full_identity="not owner")
        bad_owner["record_sha256"] = None
        bad_owner["record_sha256"] = digest(bad_owner)
        self._write_decision(bad_owner)
        with self.assertRaises(v103.RegistryV103Blocked):
            v103.append_source_qualification(self.registry, self.decision_path, repo=ROOT)

    def test_corrupt_decision_existing_conflicting_suffix_and_pending_fail_closed(self):
        self.decision_path.write_bytes(b"not-json")
        with self.assertRaises(v103.RegistryV103Blocked):
            v103.append_source_qualification(self.registry, self.decision_path, repo=ROOT)
        self._write_decision(self.decision)
        v103.append_source_qualification(self.registry, self.decision_path, repo=ROOT)
        final_event = v102._event_files(self.registry)[-1][2]
        final_event.write_bytes(final_event.read_bytes() + b" ")
        with self.assertRaises(v103.RegistryV103Blocked):
            v103.verify_registry(self.registry, repo=ROOT)

    def test_source_resolver_recognizes_only_scoped_gate_and_preserves_original_map(self):
        v103.append_source_qualification(self.registry, self.decision_path, repo=ROOT)
        result = resolver.effective_source_map(registry_root=self.registry, repo=ROOT)
        self.assertEqual(result["effective_map_sha256"], v103.BASE_EFFECTIVE_SOURCE_MAP_SHA256)
        transition = result["retirement_preflight_source_transition"]
        self.assertEqual(transition["source_path"], v103.CONTROLLER)
        self.assertEqual(transition["historical_sha256"], v103.OLD_CONTROLLER_SHA256)
        self.assertEqual(transition["effective_sha256"], v103.sha(ROOT / v103.CONTROLLER))
        self.assertEqual(transition["date_scope"], ["2023-06-27"])
        self.assertFalse(transition["production_authority_granted"])

    def test_v105_accepts_original_exception_decision_and_additive_source_gate(self):
        v103.append_source_qualification(self.registry, self.decision_path, repo=ROOT)
        exception = successor.verify_exception_authority(self.registry, repo=ROOT)
        mapping = successor.verify_effective_source_authority(self.registry, repo=ROOT)
        self.assertEqual(exception["registry_sequence"], 48)
        self.assertEqual(mapping["effective_map_sha256"], v103.BASE_EFFECTIVE_SOURCE_MAP_SHA256)
        self.assertEqual(mapping["retirement_preflight_source_transition"]["date_scope"],
                         ["2023-06-27"])

    def test_controller_pin_transition_requires_exact_accepted_source_gate(self):
        with self.assertRaises(RuntimeError):
            batch._effective_predecessor_pin(v103.CONTROLLER,
                v103.OLD_CONTROLLER_SHA256, registry_root=self.registry)
        v103.append_source_qualification(self.registry, self.decision_path, repo=ROOT)
        current, transition = batch._effective_predecessor_pin(v103.CONTROLLER,
            v103.OLD_CONTROLLER_SHA256, registry_root=self.registry)
        self.assertEqual(current, v103.sha(ROOT / v103.CONTROLLER))
        self.assertEqual(transition["source_path"], v103.CONTROLLER)
        with self.assertRaisesRegex(RuntimeError, "ACCEPTED_IMPLEMENTATION_MISSING"):
            batch._effective_predecessor_pin("tools/unrelated.py",
                v103.OLD_CONTROLLER_SHA256, registry_root=self.registry)

    def test_real_controller_predecessor_function_applies_only_accepted_overlay(self):
        v103.append_source_qualification(self.registry, self.decision_path, repo=ROOT)
        predecessor = self.work / "predecessor"
        design = self.work / "frozen_design"
        predecessor.mkdir()
        design.mkdir()
        package_path = predecessor / "package_manifest_verified_v100.json"
        package_path.write_text(json.dumps({
            "sources": {v103.CONTROLLER: v103.OLD_CONTROLLER_SHA256},
            "evidence": {},
        }), encoding="utf-8")
        (predecessor / "repair_verification_report_v100.json").write_text(json.dumps({
            "is_ready": True, "verified_scratch_release": True,
            "protected_authorities_unchanged": True,
        }), encoding="utf-8")
        (predecessor / "batch_authority_inventory.json").write_text(json.dumps({
            "protected_hashes": {v103.CONTROLLER: v103.OLD_CONTROLLER_SHA256},
        }), encoding="utf-8")
        manifest = design / "bulk_recovery_manifest_v100.jsonl"
        calls = design / "frozen_reconstruction_call_inputs_v100.jsonl"
        manifest.write_text("fixture manifest\n", encoding="utf-8")
        calls.write_text("fixture calls\n", encoding="utf-8")
        with (
            patch.object(batch, "PREDECESSOR", predecessor),
            patch.object(batch, "PREDECESSOR_SHA", v103.sha(package_path)),
            patch.object(batch.base, "DESIGN", design),
            patch.object(batch.base, "MANIFEST_SHA", v103.sha(manifest)),
            patch.object(batch.base, "CALLS_SHA", v103.sha(calls)),
        ):
            reference, pins = batch.verify_predecessor(registry_root=self.registry)
        self.assertEqual(pins[v103.CONTROLLER], v103.sha(ROOT / v103.CONTROLLER))
        self.assertEqual(reference["successor_source_transition"]["date_scope"],
                         ["2023-06-27"])

    def test_actual_controller_cli_preflight_binds_overlay_and_selects_only_june27(self):
        v103.append_source_qualification(self.registry, self.decision_path, repo=ROOT)
        fixture_root = self.work / "repo"
        fixture_root.mkdir()
        out = fixture_root / "artifacts/current_run/preflight"
        (fixture_root / "artifacts/current_run/terminal_output").mkdir(parents=True)
        predecessor = fixture_root / "predecessor"
        predecessor.mkdir()
        package_path = predecessor / "package_manifest_verified_v100.json"
        package_path.write_text(json.dumps({
            "sources": {v103.CONTROLLER: v103.OLD_CONTROLLER_SHA256}, "evidence": {},
        }), encoding="utf-8")
        (predecessor / "repair_verification_report_v100.json").write_text(json.dumps({
            "is_ready": True, "verified_scratch_release": True,
            "protected_authorities_unchanged": True,
        }), encoding="utf-8")
        (predecessor / "batch_authority_inventory.json").write_text(json.dumps({
            "protected_hashes": {v103.CONTROLLER: v103.OLD_CONTROLLER_SHA256},
        }), encoding="utf-8")
        design = fixture_root / "design"
        design.mkdir()
        manifest = design / "bulk_recovery_manifest_v100.jsonl"
        calls = design / "frozen_reconstruction_call_inputs_v100.jsonl"
        manifest.write_text("fixture manifest\n", encoding="utf-8")
        calls.write_text("fixture calls\n", encoding="utf-8")
        for relative in (v103.CONTROLLER,
                "tools/workflow/historical_replay/production_configuration_qualification_v100.py",
                "tools/workflow/historical_replay/production_immutable_reference_receipt_v100.py"):
            target = fixture_root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes((ROOT / relative).read_bytes())
        state_root = fixture_root / "storage"
        governance = DispositionVolumeGovernance(
            state_root, fixture_mode=True, free_provider=lambda: 200 * GIB)
        rows = [
            {"decision_date": "2023-06-26", "binding": {"fixture": "accepted"}},
            {"decision_date": "2023-06-27", "binding": {"fixture": "june27"}},
            {"decision_date": "2023-06-28", "binding": {"fixture": "later"}},
        ]
        source_resolver = batch.qualified_successor_sources.effective_source_map
        predecessor_verifier = batch.verify_predecessor
        def verify_fixture_predecessor():
            return predecessor_verifier(registry_root=self.registry)
        def resolve_fixture_transition(*, registry_root, repo):
            return source_resolver(registry_root=registry_root, repo=ROOT)
        argv = ["capacity_capped_production_recovery_batch_v100.py", "--preflight",
                "--batch-id", v103.BATCH_ID, "--max-dates", "1"]
        with (
            patch.object(batch, "ROOT", fixture_root),
            patch.object(batch, "OUT", out),
            patch.object(batch, "PREDECESSOR", predecessor),
            patch.object(batch, "PREDECESSOR_SHA", v103.sha(package_path)),
            patch.object(batch, "RESOLVER", fixture_root / "tools/workflow/historical_replay/production_configuration_qualification_v100.py"),
            patch.object(batch, "RECEIPT_ADAPTER", fixture_root / "tools/workflow/historical_replay/production_immutable_reference_receipt_v100.py"),
            patch.object(batch, "state_governance", return_value=governance),
            patch.object(batch, "verify_predecessor", side_effect=verify_fixture_predecessor),
            patch.object(batch, "frozen_rows", return_value=rows),
            patch.object(batch, "verified_accepted_dates", return_value={"2023-06-26": {"kind": "FIXTURE_ACCEPTED"}}),
            patch.object(batch, "qualification", return_value={"fixture_payload": "a" * 64}),
            patch.object(batch.base, "DESIGN", design),
            patch.object(batch.base, "MANIFEST_SHA", v103.sha(manifest)),
            patch.object(batch.base, "CALLS_SHA", v103.sha(calls)),
            patch.object(batch.qualified_successor_sources, "effective_source_map", side_effect=resolve_fixture_transition),
            patch.object(sys, "argv", argv),
        ):
            import contextlib, io
            captured = io.StringIO()
            with contextlib.redirect_stdout(captured):
                exit_code = batch.main()
        self.assertEqual(exit_code, 0, captured.getvalue())
        envelope = json.loads((out / "batches" / v103.BATCH_ID / "batch_manifest.json").read_text())
        candidate = envelope["manifest"]
        self.assertEqual(candidate["selected_dates"], ["2023-06-27"])
        self.assertEqual(candidate["plan"]["dates"], ["2023-06-27"])
        self.assertEqual(candidate["plan"]["source_pins"][v103.CONTROLLER],
                         v103.sha(ROOT / v103.CONTROLLER))
        transition = candidate["plan"]["permit"]["batch_inventory"]["successor_source_transition"]
        self.assertEqual(transition["date_scope"], ["2023-06-27"])
        self.assertFalse(candidate["recovery_executed"])
        self.assertIsNone(candidate["lease"])

    def test_no_live_registry_write_without_explicit_flag(self):
        with self.assertRaisesRegex(v103.RegistryV103Blocked,
                                    "EXPLICIT_LIVE_REGISTRY_AUTHORIZATION_REQUIRED"):
            v103.append_source_qualification(ROOT / "workflow/governance/decision_registry_v100",
                self.decision_path, repo=ROOT)

    def test_documented_direct_windows_cli_imports_without_pythonpath(self):
        env = dict(__import__("os").environ)
        env.pop("PYTHONPATH", None)
        for script in (
            ROOT / "tools/workflow/governance/signalforge_admin_registry_successor_v103.py",
            ROOT / "tools/workflow/historical_replay/sustain103_june27_one_date_successor_v105.py",
        ):
            with self.subTest(script=script.name):
                completed = subprocess.run(
                    [sys.executable, "-B", str(script), "--help"], cwd=ROOT, env=env,
                    text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    timeout=30, check=False)
                self.assertEqual(completed.returncode, 0, completed.stdout)
                self.assertIn("usage:", completed.stdout.lower())


if __name__ == "__main__":
    unittest.main(verbosity=2)
